import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { toast } from 'sonner';
import { HistoryPage, groupMeetingsByDate } from '../src/pages/HistoryPage';
import { KnowledgeBasePage } from '../src/pages/KnowledgeBasePage';
import { ApiClientError, type LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useKbStore } from '../src/stores/kbStore';
import type {
  CitationItem,
  HistoryMeetingItem,
  KbDocumentPreviewResponse,
  KbDocumentSummary,
  KbTermItem,
  KnowledgeBaseListResponse,
  MeetingQaItem,
  MeetingSummaryDocument,
} from '../src/types/contract';

function makeDeferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function makeMeeting(overrides: Partial<HistoryMeetingItem> = {}): HistoryMeetingItem {
  return {
    id: 'mtg_1',
    title: '需求评审会',
    status: 'ended',
    source_mode: 'mock',
    started_at: new Date().toISOString(),
    ended_at: new Date().toISOString(),
    duration_s: 300,
    speaker_count: 2,
    utterance_count: 3,
    segment_count: 1,
    has_summary: true,
    ...overrides,
  };
}

describe('M6-UI-003 Phase 3 — Knowledge Base & History Workspace Redesign', () => {
  beforeEach(() => {
    localStorage.clear();
    useKbStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: true,
      wsState: 'connected',
      apiClient: null,
      lastWsError: null,
    });
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('KnowledgeBasePage renders EmptyState for 0 docs, handles full-area drag-and-drop upload into enterprise table, and opens Radix Sheet preview', async () => {
    const toastSuccessSpy = vi.spyOn(toast, 'success').mockImplementation(() => 'toast-kb-1');

    const kbList: KnowledgeBaseListResponse = {
      items: [
        {
          id: 'default',
          name: '默认知识库',
          description: '核心业务需求',
          enabled: true,
          doc_count: 0,
          chunk_count: 0,
          embedding_provider: 'mock',
          embedding_model: 'mock-embed',
          embedding_dim: 64,
          needs_reindex: false,
          created_at: '2026-11-23T08:00:00Z',
          updated_at: '2026-11-23T08:00:00Z',
        },
      ],
      active_embedding: {
        provider: 'mock',
        model: 'mock-embed',
        is_mock: true,
      },
    };

    const uploadedDoc: KbDocumentSummary = {
      id: 'doc_drag_1',
      kb_id: 'default',
      filename: '会员等级PRD-V3.md',
      version: 'V3',
      file_ext: '.md',
      file_size: 2048,
      status: 'ready',
      error_message: '',
      chunk_count: 3,
      enabled: true,
      created_at: '2026-11-23T09:00:00Z',
      updated_at: '2026-11-23T09:00:00Z',
    };

    const previewData: KbDocumentPreviewResponse = {
      document: uploadedDoc,
      content_md: '# 会员等级 V3\n\n升级阈值调整为 5000 成长值。',
      chunks: [
        {
          id: 'chk_v3_1',
          chunk_index: 0,
          heading_path: '会员等级 V3 › 1. 升级规则',
          content: '升级阈值调整为 **5000** 成长值。',
          char_count: 16,
        },
      ],
    };

    const uploadSpy = vi.fn(async () => ({ ...uploadedDoc, is_mock: true }));
    const previewSpy = vi.fn(async () => previewData);

    const mockApi = {
      listKnowledgeBases: vi.fn(async () => kbList),
      listKbDocuments: vi.fn(async () => []),
      uploadKbDocument: uploadSpy,
      getKbDocumentPreview: previewSpy,
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApi });
    render(<KnowledgeBasePage />);

    // 1. Refined EmptyState appears when KB has 0 docs (no permanent giant dashed box)
    expect(await screen.findByTestId('kb-empty-state')).toBeInTheDocument();
    expect(screen.queryByTestId('kb-document-table')).not.toBeInTheDocument();
    expect(screen.getByTestId('kb-upload-btn')).toBeInTheDocument();

    // 2. Non-file drags (text/empty types) do NOT activate overlay; file drag activates & window dragend clears
    const workspace = screen.getByTestId('kb-workspace-dropzone');
    fireEvent.dragEnter(workspace, { dataTransfer: { types: ['text/plain'], files: [] } });
    expect(screen.queryByTestId('kb-drag-overlay')).not.toBeInTheDocument();
    fireEvent.dragEnter(workspace, { dataTransfer: { types: [], files: [] } });
    expect(screen.queryByTestId('kb-drag-overlay')).not.toBeInTheDocument();

    fireEvent.dragEnter(workspace, { dataTransfer: { types: ['Files'], files: [] } });
    expect(screen.getByTestId('kb-drag-overlay')).toBeInTheDocument();
    fireEvent(window, new Event('dragend'));
    expect(screen.queryByTestId('kb-drag-overlay')).not.toBeInTheDocument();

    // Drag a real .md file and drop it
    fireEvent.dragEnter(workspace, { dataTransfer: { types: ['Files'], files: [] } });
    expect(screen.getByTestId('kb-drag-overlay')).toBeInTheDocument();

    const droppedFile = new File(['# 会员等级 V3'], '会员等级PRD-V3.md', {
      type: 'text/markdown',
    });
    fireEvent.drop(workspace, {
      dataTransfer: { files: [droppedFile] },
    });

    expect(screen.queryByTestId('kb-drag-overlay')).not.toBeInTheDocument();
    expect(screen.getByTestId('kb-import-scope-notice')).toHaveTextContent(droppedFile.name);
    expect(uploadSpy).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('kb-import-scope-cancel'));
    expect(uploadSpy).not.toHaveBeenCalled();
    fireEvent.drop(workspace, { dataTransfer: { files: [droppedFile] } });
    fireEvent.click(screen.getByTestId('kb-import-scope-confirm'));
    await waitFor(() => {
      expect(uploadSpy).toHaveBeenCalledTimes(1);
      expect(uploadSpy).toHaveBeenCalledWith('default', droppedFile, 'ask');
    });

    // 3. Enterprise document table renders with 48px row (h-12) and toast.success fired
    const table = await screen.findByTestId('kb-document-table');
    const row = within(table).getByTestId('doc-row-doc_drag_1');
    expect(row.className).toContain('h-12');
    expect(row).toHaveTextContent('会员等级PRD-V3.md');
    expect(row).toHaveTextContent('V3');
    await waitFor(() => {
      expect(toastSuccessSpy).toHaveBeenCalledWith(expect.stringContaining('会员等级PRD-V3.md'));
    });

    // 4. Clicking preview button opens Radix Sheet preview drawer
    fireEvent.click(within(row).getByLabelText('预览 会员等级PRD-V3.md'));
    const sheet = await screen.findByTestId('document-preview-drawer');
    expect(previewSpy).toHaveBeenCalledWith('doc_drag_1');
    expect(await within(sheet).findByTestId('preview-chunk-chk_v3_1')).toHaveTextContent(
      '升级阈值调整为 5000 成长值。',
    );
    fireEvent.click(within(sheet).getByRole('button', { name: '按分块查看' }));
    expect(within(sheet).getByRole('button', { name: '完整原文' })).toBeVisible();
    fireEvent.keyDown(within(sheet).getByRole('button', { name: '文档操作' }), { key: 'Enter' });
    expect(await screen.findByRole('menuitem', { name: /重解析 会员等级PRD-V3.md/ })).toBeVisible();
    fireEvent.click(screen.getByRole('menuitem', { name: /删除文档/ }));
    const confirmation = await screen.findByTestId('delete-doc-dialog');
    expect(confirmation).toHaveTextContent('会员等级PRD-V3.md');
    fireEvent.click(within(confirmation).getByRole('button', { name: '取消' }));
    expect(row).toBeInTheDocument();
  });

  it('GlossaryTab guards against async race conditions when rapidly switching between KBs', async () => {
    const slowKbADeferred = makeDeferred<{ kb_id: string; items: KbTermItem[] }>();
    const fastKbBDeferred = makeDeferred<{ kb_id: string; items: KbTermItem[] }>();

    const termA: KbTermItem = {
      id: 'term_stale_a',
      kb_id: 'kb_a',
      term: '旧库术语A',
      definition: '来自较慢请求的过时术语',
      source_chunk_id: null,
      source_doc_id: null,
      source_doc_name: null,
      source_heading_path: null,
      created_at: '2026-11-23T08:00:00Z',
      updated_at: '2026-11-23T08:00:00Z',
    };

    const termB: KbTermItem = {
      id: 'term_fresh_b',
      kb_id: 'kb_b',
      term: '新库术语B',
      definition: '当前选中知识库的最新术语',
      source_chunk_id: null,
      source_doc_id: null,
      source_doc_name: null,
      source_heading_path: null,
      created_at: '2026-11-23T08:05:00Z',
      updated_at: '2026-11-23T08:05:00Z',
    };

    const listKbTermsSpy = vi.fn((kbId: string) => {
      if (kbId === 'kb_a') {
        return slowKbADeferred.promise;
      }
      return fastKbBDeferred.promise;
    });

    const mockApi = {
      listKnowledgeBases: vi.fn(async () => ({
        items: [
          {
            id: 'kb_a',
            name: '知识库A',
            description: '',
            enabled: true,
            doc_count: 1,
            chunk_count: 1,
            embedding_provider: 'mock',
            embedding_model: 'mock-embed',
            embedding_dim: 64,
            needs_reindex: false,
            created_at: '2026-11-23T08:00:00Z',
            updated_at: '2026-11-23T08:00:00Z',
          },
          {
            id: 'kb_b',
            name: '知识库B',
            description: '',
            enabled: true,
            doc_count: 1,
            chunk_count: 1,
            embedding_provider: 'mock',
            embedding_model: 'mock-embed',
            embedding_dim: 64,
            needs_reindex: false,
            created_at: '2026-11-23T08:01:00Z',
            updated_at: '2026-11-23T08:01:00Z',
          },
        ],
        active_embedding: { provider: 'mock', model: 'mock-embed', is_mock: true },
      })),
      listKbDocuments: vi.fn(async () => []),
      listKbTerms: listKbTermsSpy,
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApi });
    render(<KnowledgeBasePage />);

    await screen.findByTestId('kb-item-kb_a');

    // Switch to Glossary tab -> starts slow request for kb_a
    fireEvent.click(screen.getByTestId('kb-tab-glossary'));
    await waitFor(() => {
      expect(listKbTermsSpy).toHaveBeenCalledWith('kb_a');
    });

    // Rapidly switch to kb_b before kb_a responds
    fireEvent.click(within(screen.getByTestId('kb-item-kb_b')).getByText('知识库B'));
    await waitFor(() => {
      expect(listKbTermsSpy).toHaveBeenCalledWith('kb_b');
    });

    // Resolve kb_b first -> Term B renders
    await act(async () => {
      fastKbBDeferred.resolve({ kb_id: 'kb_b', items: [termB] });
      await Promise.resolve();
    });
    expect(await screen.findByTestId('term-row-term_fresh_b')).toHaveTextContent('新库术语B');

    // Now stale slow kb_a resolves late -> MUST NOT overwrite kb_b's terms!
    await act(async () => {
      slowKbADeferred.resolve({ kb_id: 'kb_a', items: [termA] });
      await Promise.resolve();
    });

    expect(screen.getByTestId('term-row-term_fresh_b')).toBeInTheDocument();
    expect(screen.queryByTestId('term-row-term_stale_a')).not.toBeInTheDocument();
  });

  it('历史追问只预览原版分块，关闭抽屉后迟到响应不能覆盖重新核验的出处', async () => {
    const citation: CitationItem = {
      doc_id: 'doc', kb_id: 'kb', version: 'v1', chunk_id: 'chunk', citation_index: 2,
      doc_name: '退款.md', heading_path: '期限', snippet: '退款期限', score: 1,
    };
    const qa: MeetingQaItem = {
      meeting_id: 'mtg_1', ask_id: 'ask', question: '退款期限？', status: 'done', is_mock: true,
      answer_md: '一周 [#2]', citations: [citation],
    };
    const original: KbDocumentPreviewResponse = {
      document: {
        id: 'doc', kb_id: 'kb', version: 'v1', filename: '退款.md', file_ext: '.md', file_size: 18,
        status: 'ready', enabled: true, error_message: '', chunk_count: 1, created_at: '', updated_at: '',
      },
      content_md: '一周',
      chunks: [{ id: 'chunk', chunk_index: 0, heading_path: '期限', content: '一周', char_count: 2 }],
    };
    const pending = makeDeferred<KbDocumentPreviewResponse>();
    const getDocumentDetail = vi.fn(async (_id: string, _signal?: AbortSignal) => original)
      .mockReturnValueOnce(pending.promise);
    useConnectionStore.setState({ apiClient: {
      listMeetings: async () => ({ items: [makeMeeting()], total: 1 }),
      getMeetingQas: async () => [
        qa, { ...qa, ask_id: 'unfinished', status: 'streaming', answer_md: '未完成的原文' },
      ],
      getDocumentDetail,
    } as unknown as LocalCoreApiClient });
    render(<HistoryPage initialTab="qa" />);
    const button = await screen.findByTestId('history-qa-citation-ask-chunk');
    expect(screen.queryByTestId('history-sidebar-mode-review')).not.toBeInTheDocument();
    expect(button).toHaveTextContent('历史引用 [#2]');
    expect(screen.getByTestId('history-qa-unfinished')).toHaveTextContent('尚无最终回答');
    expect(screen.queryByText('未完成的原文')).not.toBeInTheDocument();
    expect(screen.queryByTestId('history-qa-citation-unfinished-chunk')).not.toBeInTheDocument();
    const close = () => fireEvent.click(screen.getByRole('button', { name: '关闭抽屉' }));
    fireEvent.click(button);
    const signal = getDocumentDetail.mock.calls[0][1];
    close();
    expect(signal?.aborted).toBe(true);

    for (const change of [{ version: 'v2' }, { kb_id: 'other-kb' }, { id: 'other-doc' }]) {
      getDocumentDetail.mockResolvedValueOnce({
        ...original, document: { ...original.document, ...change },
      });
      fireEvent.click(button);
      expect(await screen.findByText(/原出处已失效/)).toBeVisible();
      if ('version' in change) await act(async () => { pending.resolve(original); });
      expect(screen.queryByTestId('preview-chunk-chunk')).not.toBeInTheDocument();
      close();
    }

    fireEvent.click(button);
    expect(await screen.findByTestId('preview-chunk-chunk')).toHaveAttribute('data-highlighted', 'true');
    expect(screen.getByTestId('preview-chunk-chunk')).toHaveTextContent('一周');
    const replacementRead = vi.fn(async () => original);
    await act(async () => {
      useConnectionStore.setState({ apiClient: {
        listMeetings: async () => ({ items: [makeMeeting()], total: 1 }),
        getDocumentDetail: replacementRead,
      } as unknown as LocalCoreApiClient });
    });
    expect(screen.queryByTestId('document-preview-drawer')).not.toBeInTheDocument();
    expect(replacementRead).not.toHaveBeenCalled();
  });

  it('跨页搜索仅加载命中会议详情，取消迟到的定位并在资料不可用时安全提示', async () => {
    const meetings = Array.from({ length: 50 }, (_, i) => makeMeeting({ id: 'recent' + i }));
    const old = makeMeeting({ id: 'old', title: '第 51 场', source_mode: 'replay', duration_s: 121 });
    const catalog = { items: [old], total: 51 };
    const slow = makeDeferred<typeof catalog>();
    const nextPage = vi.fn(async (_signal?: AbortSignal) => catalog)
      .mockReturnValueOnce(slow.promise)
      .mockRejectedValueOnce(new Error('INTERNAL_SENTINEL'))
      .mockResolvedValueOnce({ items: [], total: 50 });
    const listMeetings = vi.fn(async ({ offset }: { offset: number }, signal?: AbortSignal) =>
      offset ? nextPage(signal) : { items: meetings, total: 51 });
    const getMeetingUtterances = vi.fn(async (id: string) => [{
      meeting_id: id, utterance_id: 'u-' + id, speaker_name: '甲', start_ms: 0, text: id + ' 的原话',
    }]);
    useConnectionStore.setState({ apiClient: {
      listMeetings, getMeetingUtterances,
      searchMeetings: async () => ({
        query: '原话', items: [old, meetings[0]].map(m => ({
          meeting_id: m.id, meeting_title: m.title, started_at: m.started_at,
          hit_type: 'utterance', utterance_id: 'u-' + m.id, snippet: '原话', start_ms: 0,
        })),
      }),
    } as unknown as LocalCoreApiClient });
    render(<HistoryPage />);
    await screen.findByTestId('history-meeting-item-recent0');
    fireEvent.change(screen.getByTestId('history-search-input'), { target: { value: '原话' } });
    fireEvent.click(screen.getByTestId('history-search-btn'));
    const oldHit = await screen.findByTestId('search-hit-0');
    fireEvent.click(oldHit);
    expect(listMeetings).toHaveBeenCalledWith({ limit: 50, offset: 50 }, expect.any(AbortSignal));
    fireEvent.click(screen.getByTestId('search-hit-1'));
    expect(nextPage.mock.calls[0][0]?.aborted).toBe(true);
    await act(async () => { slow.resolve(catalog); });
    expect(await screen.findByTestId('history-utterance-u-recent0')).toHaveAttribute('data-highlighted', 'true');

    for (let attempt = 0; attempt < 2; ++attempt) {
      fireEvent.click(oldHit);
      expect(await screen.findByRole('alert')).toHaveTextContent('无法核对该场会议');
      expect(screen.queryByText(/INTERNAL_SENTINEL/)).toBeNull();
      expect(getMeetingUtterances).not.toHaveBeenCalledWith('old');
    }
    fireEvent.click(oldHit);
    expect(await screen.findByTestId('history-utterance-u-old')).toHaveAttribute('data-highlighted', 'true');
    const header = screen.getByTestId('history-hero-card');
    expect(header).toHaveTextContent('第 51 场');
    expect(header).toHaveTextContent('导入回放数据');
    expect(header).not.toHaveTextContent('实时采集');
    expect(header).toHaveTextContent('00:02:01');
    expect(getMeetingUtterances.mock.calls.map(([id]) => id)).toEqual(['recent0', 'old']);
  });

  it('首页删除一场后仍能定位原第 51 场，不跳过缩短后的第一页末尾', async () => {
    const rows = Array.from({ length: 51 }, (_, i) => makeMeeting({ id: 'm' + i, title: '会议' + i }));
    const old = rows[50];
    const listMeetings = vi.fn(async ({ offset, limit }: { offset: number; limit: number }) =>
      ({ items: rows.slice(offset, offset + limit), total: rows.length }));
    useConnectionStore.setState({ apiClient: {
      listMeetings,
      deleteMeeting: async (id: string) => { rows.splice(rows.findIndex(m => m.id === id), 1); },
      getMeetingUtterances: async (id: string) => [{
        meeting_id: id, utterance_id: 'u-' + id, speaker_name: '甲', start_ms: 0, text: '原话',
      }],
      searchMeetings: async () => ({ query: '原话', items: [{
        meeting_id: old.id, meeting_title: old.title, started_at: old.started_at,
        hit_type: 'utterance', utterance_id: 'u-m50', snippet: '原话', start_ms: 0,
      }] }),
    } as unknown as LocalCoreApiClient });
    render(<HistoryPage />);
    fireEvent.click(await screen.findByTestId('delete-meeting-btn-m1'));
    fireEvent.click(await screen.findByTestId('confirm-delete-meeting-btn-m1'));
    await waitFor(() => expect(screen.queryByTestId('history-meeting-item-m1')).toBeNull());
    fireEvent.change(screen.getByTestId('history-search-input'), { target: { value: '原话' } });
    fireEvent.click(screen.getByTestId('history-search-btn'));
    fireEvent.click(await screen.findByTestId('search-hit-0'));
    expect(await screen.findByTestId('history-utterance-u-m50')).toHaveAttribute('data-highlighted', 'true');
    expect(listMeetings).toHaveBeenLastCalledWith({ limit: 50, offset: 49 }, expect.any(AbortSignal));
  });

  it('HistoryPage groups meetings by 今天/本周/更早, defaults to reading-first Markdown summary with Edit/Save toggle, and switches left pane for embedded search', async () => {
    const toastSuccessSpy = vi.spyOn(toast, 'success').mockImplementation(() => 'toast-hist-1');

    const now = new Date();
    const todayIso = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 10, 30).toISOString();
    const weekAgoDate = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 3, 14, 0);
    const earlierDate = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 15, 9, 0);

    const meetings: HistoryMeetingItem[] = [
      makeMeeting({ id: 'mtg_today', title: '今日早会', started_at: todayIso, has_summary: true }),
      makeMeeting({
        id: 'mtg_week',
        title: '本周需求对齐',
        started_at: weekAgoDate.toISOString(),
        has_summary: false,
      }),
      makeMeeting({
        id: 'mtg_earlier',
        title: '上月架构评审',
        started_at: earlierDate.toISOString(),
        has_summary: true,
      }),
    ];

    // Pure helper sanity check
    const grouped = groupMeetingsByDate(meetings, now);
    expect(grouped.map((g) => g.label)).toEqual(['今天', '本周', '更早']);

    const updateSummarySpy = vi.fn(async (_id: string, payload: { content_md: string; expected_revision: number }) => ({
      meeting_id: 'mtg_today',
      content_md: payload.content_md,
      model: 'qwen-plus',
      provider: 'qwen',
      is_mock: false,
      used_map_reduce: false,
      template_id: 'prd_review',
      revision: (payload.expected_revision ?? 1) + 1,
      created_at: todayIso,
      updated_at: todayIso,
    }));

    const mockApi = {
      listMeetings: vi.fn(async () => ({ items: meetings, total: 3 })),
      getMeetingUtterances: vi.fn(async (id: string) => [
        {
          utterance_id: `utt_${id}`,
          meeting_id: id,
          speaker_id: 'spk_1',
          speaker_name: '产品经理',
          speaker_color: '#3370FF',
          channel: 'loopback' as const,
          text: id === 'mtg_earlier' ? '上月确定的核心容灾方案。' : '今天的同步内容。',
          start_ms: 8000,
          end_ms: 11000,
          is_mock: false,
        },
      ]),
      getMeetingSegments: vi.fn(async () => []),
      getMeetingQas: vi.fn(async () => []),
      getMeetingSummary: vi.fn(async (id: string) => ({
        meeting_id: id,
        content_md: `# 纪要：${id}\n\n- 关键结论：**按计划上线**`,
        model: 'qwen-plus',
        provider: 'qwen',
        is_mock: true,
        used_map_reduce: false,
        template_id: 'prd_review',
        revision: 1,
        created_at: todayIso,
        updated_at: todayIso,
      })),
      updateMeetingSummary: updateSummarySpy,
      searchMeetings: vi.fn(async () => ({
        query: '容灾方案',
        items: [
          {
            meeting_id: 'mtg_earlier',
            meeting_title: '上月架构评审',
            started_at: earlierDate.toISOString(),
            hit_type: 'transcript' as const,
            utterance_id: 'utt_mtg_earlier',
            segment_id: null,
            speaker_name: '产品经理',
            start_ms: 8000,
            snippet: '上月确定的核心容灾方案。',
          },
        ],
      })),
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApi });
    render(<HistoryPage />);

    // 1. Date grouping sections render in left panel
    expect(await screen.findByTestId('history-date-group-today')).toHaveTextContent('今天');
    expect(screen.getByTestId('history-date-group-week')).toHaveTextContent('本周');
    expect(screen.getByTestId('history-date-group-earlier')).toHaveTextContent('更早');

    // 2. Default tab is 'summary' in reading-first Markdown view (no raw textarea visible)
    const preview = await screen.findByTestId('history-summary-preview');
    expect(preview).toHaveTextContent('按计划上线');
    expect(screen.queryByTestId('history-summary-editor')).not.toBeInTheDocument();
    expect(screen.getByTestId('mock-mode-badge')).toBeInTheDocument();

    // 3. Click "编辑纪要" -> edit -> save -> toast.success + returns cleanly to reading view
    fireEvent.click(screen.getByTestId('edit-summary-btn'));
    const editor = screen.getByTestId('history-summary-editor');
    fireEvent.change(editor, {
      target: { value: '# 纪要：mtg_today\n\n- 修订结论：提前两天发布' },
    });
    fireEvent.click(screen.getByTestId('history-save-summary-btn'));

    await waitFor(() => {
      expect(updateSummarySpy).toHaveBeenCalledWith('mtg_today', {
        content_md: '# 纪要：mtg_today\n\n- 修订结论：提前两天发布',
        expected_revision: 1,
      });
    });
    expect(await screen.findByTestId('history-summary-preview')).toHaveTextContent(
      '提前两天发布',
    );
    expect(screen.queryByTestId('history-summary-editor')).not.toBeInTheDocument();
    expect(toastSuccessSpy).toHaveBeenCalledWith('会议纪要修改已保存');

    // 4. Embedded cross-meeting search switches left list to search hits & jumps to target utterance
    fireEvent.change(screen.getByTestId('history-search-input'), {
      target: { value: '容灾方案' },
    });
    fireEvent.click(screen.getByTestId('history-search-btn'));

    const searchPanel = await screen.findByTestId('history-search-results');
    expect(screen.queryByTestId('history-meeting-list')).not.toBeInTheDocument();
    fireEvent.click(within(searchPanel).getByTestId('search-hit-0'));

    const targetUtterance = await screen.findByTestId('history-utterance-utt_mtg_earlier');
    expect(targetUtterance).toHaveAttribute('data-highlighted', 'true');
    expect(screen.getByTestId('history-selected-title')).toHaveTextContent('上月架构评审');
    const exportTrigger = screen.getByRole('button', { name: '导出转写' });
    fireEvent.keyDown(exportTrigger, { key: 'Enter' });
    const menu = await screen.findByRole('menu');
    expect(within(menu).getAllByRole('menuitem')).toHaveLength(4);
    fireEvent.keyDown(menu, { key: 'Escape' });

    // Clearing search restores the date-grouped meeting list
    fireEvent.click(screen.getByTestId('history-clear-search-btn'));
    expect(await screen.findByTestId('history-meeting-list')).toBeInTheDocument();
  });

  it('HistoryPage guards against async race conditions when rapidly switching between meetings', async () => {
    const slowSummaryDeferred = makeDeferred<MeetingSummaryDocument>();
    const fastSummaryDeferred = makeDeferred<MeetingSummaryDocument>();

    const meetings: HistoryMeetingItem[] = [
      makeMeeting({ id: 'mtg_slow', title: '慢加载会议' }),
      makeMeeting({ id: 'mtg_fast', title: '快加载会议' }),
    ];

    const getMeetingSummarySpy = vi.fn((id: string) => {
      if (id === 'mtg_slow') {
        return slowSummaryDeferred.promise;
      }
      return fastSummaryDeferred.promise;
    });

    const mockApi = {
      listMeetings: vi.fn(async () => ({ items: meetings, total: 2 })),
      getMeetingUtterances: vi.fn(async () => []),
      getMeetingSegments: vi.fn(async () => []),
      getMeetingQas: vi.fn(async () => []),
      getMeetingSummary: getMeetingSummarySpy,
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApi });
    render(<HistoryPage />);

    // Wait for initial auto-selection of mtg_slow to kick off its slow fetch
    await waitFor(() => {
      expect(getMeetingSummarySpy).toHaveBeenCalledWith('mtg_slow');
    });

    // Rapidly click mtg_fast before mtg_slow finishes
    fireEvent.click(
      within(screen.getByTestId('history-meeting-item-mtg_fast')).getByText('快加载会议'),
    );
    await waitFor(() => {
      expect(getMeetingSummarySpy).toHaveBeenCalledWith('mtg_fast');
    });

    // Resolve mtg_fast first -> Fast Summary displays
    await act(async () => {
      fastSummaryDeferred.resolve({
        meeting_id: 'mtg_fast',
        content_md: '# 快加载会议纪要\n\n这是当前选中会议的最新纪要。',
        model: 'qwen-plus',
        provider: 'qwen',
        is_mock: false,
        used_map_reduce: false,
        template_id: 'prd_review',
        revision: 1,
        created_at: '2026-11-23T09:00:00Z',
        updated_at: '2026-11-23T09:00:00Z',
      });
      await Promise.resolve();
    });
    expect(await screen.findByTestId('history-summary-preview')).toHaveTextContent(
      '这是当前选中会议的最新纪要。',
    );

    // Resolve stale slower mtg_slow later -> MUST NOT clobber mtg_fast!
    await act(async () => {
      slowSummaryDeferred.resolve({
        meeting_id: 'mtg_slow',
        content_md: '# 过时的慢加载会议纪要\n\n绝不能覆盖当前会议。',
        model: 'qwen-plus',
        provider: 'qwen',
        is_mock: false,
        used_map_reduce: false,
        template_id: 'prd_review',
        revision: 1,
        created_at: '2026-11-23T08:00:00Z',
        updated_at: '2026-11-23T08:00:00Z',
      });
      await Promise.resolve();
    });

    const preview = screen.getByTestId('history-summary-preview');
    expect(preview).toHaveTextContent('这是当前选中会议的最新纪要。');
    expect(preview).not.toHaveTextContent('过时的慢加载会议纪要');
  });

  // =========================================================================
  // PR #33 Reviewer Regression Tests
  // =========================================================================
  it('HistoryPage does not lock out Generate button on Meeting B when switching away from in-flight generateMeetingSummary on Meeting A (HIGH #2)', async () => {
    const genADeferred = makeDeferred<MeetingSummaryDocument>();
    const meetings: HistoryMeetingItem[] = [
      makeMeeting({ id: 'mtg_a', title: '会议A', has_summary: false }),
      makeMeeting({ id: 'mtg_b', title: '会议B', has_summary: false }),
    ];

    const generateSummarySpy = vi.fn((meetingId: string) => {
      if (meetingId === 'mtg_a') {
        return genADeferred.promise;
      }
      return Promise.resolve({
        meeting_id: meetingId,
        content_md: '# 会议B纪要',
        model: 'qwen-plus',
        provider: 'qwen',
        is_mock: false,
        used_map_reduce: false,
        template_id: 'prd_review',
        revision: 1,
        created_at: '2026-11-23T10:00:00Z',
        updated_at: '2026-11-23T10:00:00Z',
      });
    });

    const mockApi = {
      listMeetings: vi.fn(async () => ({ items: meetings, total: 2 })),
      getMeetingUtterances: vi.fn(async () => []),
      getMeetingSegments: vi.fn(async () => []),
      getMeetingQas: vi.fn(async () => []),
      getMeetingSummary: vi.fn(async () => {
        throw new ApiClientError('Summary not found', 404, 'SUMMARY_NOT_FOUND');
      }),
      generateMeetingSummary: generateSummarySpy,
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApi });
    render(<HistoryPage />);

    // Trigger generate on Meeting A (stays in-flight)
    const genBtnA = await screen.findByTestId('history-generate-summary-btn');
    fireEvent.click(genBtnA);
    expect(generateSummarySpy).toHaveBeenCalledWith('mtg_a', {
      force_regenerate: false,
      template_id: 'prd_review',
      expected_revision: undefined,
      confirm_overwrite: undefined,
    });
    expect(screen.getByTestId('history-generate-summary-btn')).toBeDisabled();

    // Switch to Meeting B while Meeting A's generation is still in-flight -> Meeting B MUST NOT be locked out!
    fireEvent.click(
      within(screen.getByTestId('history-meeting-item-mtg_b')).getByText('会议B'),
    );
    const genBtnB = await screen.findByTestId('history-generate-summary-btn');
    expect(genBtnB).not.toBeDisabled();

    // Settle Meeting A's generation -> must NOT clobber Meeting B, and must unconditionally clear mtg_a busy state
    await act(async () => {
      genADeferred.resolve({
        meeting_id: 'mtg_a',
        content_md: '# 会议A迟到的纪要',
        model: 'qwen-plus',
        provider: 'qwen',
        is_mock: false,
        used_map_reduce: false,
        template_id: 'prd_review',
        revision: 1,
        created_at: '2026-11-23T10:00:00Z',
        updated_at: '2026-11-23T10:00:00Z',
      });
      await Promise.resolve();
    });

    // Meeting B still has no summary and remains clickable
    expect(screen.queryByTestId('history-summary-preview')).not.toBeInTheDocument();
    expect(screen.getByTestId('history-generate-summary-btn')).not.toBeDisabled();

    // Switching back to Meeting A also shows an unlocked button (no stuck spinner!)
    fireEvent.click(
      within(screen.getByTestId('history-meeting-item-mtg_a')).getByText('会议A'),
    );
    expect(await screen.findByTestId('history-generate-summary-btn')).not.toBeDisabled();
  });

  it('GlossaryTab does not lock out Extract button on KB switch and blocks A -> B -> A stale extract overwrite (HIGH #3)', async () => {
    const extractADeferred = makeDeferred<{
      kb_id: string;
      extracted_count: number;
      skipped_count: number;
      is_mock: boolean;
      items: KbTermItem[];
    }>();

    let kbALoadCount = 0;
    const freshTermA2: KbTermItem = {
      id: 'term_fresh_a2',
      kb_id: 'kb_a',
      term: '最新刷新术语A2',
      definition: '切回A后拉取的最新术语',
      source_chunk_id: null,
      source_doc_id: null,
      source_doc_name: null,
      source_heading_path: null,
      created_at: '2026-11-23T10:02:00Z',
      updated_at: '2026-11-23T10:02:00Z',
    };
    const staleExtractedA1: KbTermItem = {
      id: 'term_stale_a1',
      kb_id: 'kb_a',
      term: '过时抽取术语A1',
      definition: '来自更早epoch的抽取响应',
      source_chunk_id: null,
      source_doc_id: null,
      source_doc_name: null,
      source_heading_path: null,
      created_at: '2026-11-23T10:00:00Z',
      updated_at: '2026-11-23T10:00:00Z',
    };

    const mockApi = {
      listKnowledgeBases: vi.fn(async () => ({
        items: [
          {
            id: 'kb_a',
            name: '知识库A',
            description: '',
            enabled: true,
            doc_count: 1,
            chunk_count: 1,
            embedding_provider: 'mock',
            embedding_model: 'mock-embed',
            embedding_dim: 64,
            needs_reindex: false,
            created_at: '2026-11-23T08:00:00Z',
            updated_at: '2026-11-23T08:00:00Z',
          },
          {
            id: 'kb_b',
            name: '知识库B',
            description: '',
            enabled: true,
            doc_count: 1,
            chunk_count: 1,
            embedding_provider: 'mock',
            embedding_model: 'mock-embed',
            embedding_dim: 64,
            needs_reindex: false,
            created_at: '2026-11-23T08:01:00Z',
            updated_at: '2026-11-23T08:01:00Z',
          },
        ],
        active_embedding: { provider: 'mock', model: 'mock-embed', is_mock: true },
      })),
      listKbDocuments: vi.fn(async () => []),
      listKbTerms: vi.fn(async (kbId: string) => {
        if (kbId === 'kb_a') {
          kbALoadCount += 1;
          return { kb_id: 'kb_a', items: kbALoadCount >= 2 ? [freshTermA2] : [] };
        }
        return { kb_id: 'kb_b', items: [] };
      }),
      extractKbTerms: vi.fn(() => extractADeferred.promise),
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApi });
    render(<KnowledgeBasePage />);

    await screen.findByTestId('kb-item-kb_a');
    fireEvent.click(screen.getByTestId('kb-tab-glossary'));
    await screen.findByTestId('glossary-tab-panel');

    // Start slow extract on kb_a -> button disabled on kb_a
    fireEvent.click(screen.getByTestId('extract-terms-btn'));
    fireEvent.click(screen.getByTestId('confirm-extract-terms-btn'));
    expect(screen.getByTestId('extract-terms-btn')).toBeDisabled();

    // Switch to kb_b -> Extract button MUST immediately be enabled (not locked out by kb_a!)
    fireEvent.click(within(screen.getByTestId('kb-item-kb_b')).getByText('知识库B'));
    await waitFor(() => {
      expect(screen.getByTestId('extract-terms-btn')).not.toBeDisabled();
    });

    // Switch BACK to kb_a (A -> B -> A) -> loads freshTermA2
    fireEvent.click(within(screen.getByTestId('kb-item-kb_a')).getByText('知识库A'));
    expect(await screen.findByTestId('term-row-term_fresh_a2')).toHaveTextContent(
      '最新刷新术语A2',
    );

    // Now the stale earlier extractKbTerms('kb_a') settles -> MUST NOT overwrite freshTermA2 AND MUST clear busy state!
    await act(async () => {
      extractADeferred.resolve({
        kb_id: 'kb_a',
        extracted_count: 1,
        skipped_count: 0,
        is_mock: true,
        items: [staleExtractedA1],
      });
      await Promise.resolve();
    });

    expect(screen.getByTestId('term-row-term_fresh_a2')).toBeInTheDocument();
    expect(screen.queryByTestId('term-row-term_stale_a1')).not.toBeInTheDocument();
    expect(screen.getByTestId('extract-terms-btn')).not.toBeDisabled();
  });

  it('HistoryPage restores the date-grouped meeting list seamlessly when Backspacing search input to empty (LOW #8)', async () => {
    const todayIso = new Date().toISOString();
    const mockApi = {
      listMeetings: vi.fn(async () => ({
        items: [makeMeeting({ id: 'mtg_bs_1', title: '回退搜索测试会', started_at: todayIso })],
        total: 1,
      })),
      getMeetingUtterances: vi.fn(async () => []),
      getMeetingSegments: vi.fn(async () => []),
      getMeetingQas: vi.fn(async () => []),
      getMeetingSummary: vi.fn(async () => ({
        meeting_id: 'mtg_bs_1',
        content_md: '# 纪要',
        model: 'mock-gpt',
        provider: 'mock',
        is_mock: true,
        used_map_reduce: false,
        template_id: 'prd_review',
        revision: 1,
        created_at: todayIso,
        updated_at: todayIso,
      })),
      searchMeetings: vi.fn(async () => ({
        query: '关键词',
        items: [],
      })),
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApi });
    render(<HistoryPage />);

    expect(await screen.findByTestId('history-date-group-today')).toBeInTheDocument();

    const searchInput = screen.getByTestId('history-search-input');
    fireEvent.change(searchInput, { target: { value: '关键词' } });
    fireEvent.click(screen.getByTestId('history-search-btn'));

    expect(await screen.findByTestId('history-search-results')).toBeInTheDocument();
    expect(screen.queryByTestId('history-meeting-list')).not.toBeInTheDocument();

    // Backspacing input to empty automatically clears search and restores grouped meeting list
    fireEvent.change(searchInput, { target: { value: '' } });

    expect(await screen.findByTestId('history-meeting-list')).toBeInTheDocument();
    expect(screen.getByTestId('history-date-group-today')).toHaveTextContent('回退搜索测试会');
    expect(screen.queryByTestId('history-search-results')).not.toBeInTheDocument();
  });
});
