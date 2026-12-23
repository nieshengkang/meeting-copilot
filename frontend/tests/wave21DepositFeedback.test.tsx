import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { HistoryPage } from '../src/pages/HistoryPage';
import { ApiClientError, type LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';

const toastMock = vi.hoisted(() => ({
  success: vi.fn(),
  error: vi.fn(),
  info: vi.fn(),
  warning: vi.fn(),
  message: vi.fn(),
  loading: vi.fn(),
  dismiss: vi.fn(),
}));

vi.mock('sonner', () => ({ toast: toastMock }));

const MEETING_A = {
  id: 'mtg_a',
  title: '会员积分V3评审',
  status: 'ended',
  source_mode: 'replay',
  started_at: '2026-11-21T10:00:00Z',
  ended_at: '2026-11-21T10:10:00Z',
  duration_s: 600,
  speaker_count: 2,
  utterance_count: 1,
  segment_count: 1,
  has_summary: true,
};

const MEETING_B = {
  ...MEETING_A,
  id: 'mtg_b',
  title: '订单退款流程评审',
  started_at: '2026-11-20T09:00:00Z',
  ended_at: '2026-11-20T09:15:00Z',
};

const SUMMARY_A = {
  meeting_id: 'mtg_a',
  content_md: '# 会议纪要：会员积分V3评审\n\nA 正文：积分滚动 12 个月到期',
  model: 'mock-gpt',
  provider: 'mock',
  is_mock: true,
  used_map_reduce: false,
  created_at: '2026-11-21T10:11:00Z',
  updated_at: '2026-11-21T10:11:00Z',
};

const SUMMARY_B = {
  ...SUMMARY_A,
  meeting_id: 'mtg_b',
  content_md: '# 会议纪要：订单退款流程评审\n\nB 正文：退款 3 个工作日到账',
};

const KB_ENABLED = {
  id: 'kb_enabled',
  name: '启用库',
  description: '',
  enabled: true,
  doc_count: 0,
  chunk_count: 0,
  embedding_provider: 'mock',
  embedding_model: 'mock-embed',
  embedding_dim: 64,
  needs_reindex: false,
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
};

const KB_DISABLED = {
  ...KB_ENABLED,
  id: 'kb_disabled',
  name: '停用库',
  enabled: false,
};

const UPLOADED_DOC = {
  id: 'doc_new',
  kb_id: 'kb_enabled',
  filename: '会员积分V3评审.md',
  version: 'V1',
  file_ext: 'md',
  file_size: 42,
  status: 'ready',
  error_message: '',
  chunk_count: 1,
  enabled: true,
  created_at: '2026-12-22T00:00:00Z',
  updated_at: '2026-12-22T00:00:00Z',
  is_mock: true,
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function setClipboard(value: unknown) {
  Object.defineProperty(navigator, 'clipboard', {
    value,
    configurable: true,
    writable: true,
  });
}

function readFileText(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(file);
  });
}

function makeApiClient(overrides: Record<string, unknown> = {}): any {
  return {
    listMeetings: vi.fn(async () => ({ items: [MEETING_A], total: 1 })),
    searchMeetings: vi.fn(async () => ({ query: '', items: [] })),
    deleteMeeting: vi.fn(async () => ({ deleted: true, meeting_id: 'mtg_a' })),
    getMeetingUtterances: vi.fn(async () => []),
    getMeetingSegments: vi.fn(async () => []),
    getMeetingQas: vi.fn(async () => []),
    getMeetingSummary: vi.fn(async (meetingId: string) =>
      meetingId === 'mtg_b' ? SUMMARY_B : SUMMARY_A,
    ),
    updateMeetingSummary: vi.fn(),
    exportMeetingSummaryMarkdown: vi.fn(async () => ({
      content: SUMMARY_A.content_md,
      filename: '会员积分V3评审-纪要.md',
      contentType: 'text/markdown; charset=utf-8',
    })),
    listKnowledgeBases: vi.fn(async () => ({ items: [KB_ENABLED] })),
    uploadKbDocument: vi.fn(async (..._args: unknown[]) => UPLOADED_DOC),
    ...overrides,
  } as unknown as LocalCoreApiClient;
}

async function clickDepositAndWaitForReady() {
  const btn = await screen.findByTestId('history-deposit-kb-btn');
  fireEvent.click(btn);
  return btn;
}

describe('Wave 21 M21-FE-005 A — 纪要沉淀防误覆盖与复制反馈', () => {
  beforeEach(() => {
    localStorage.clear();
    useSettingsStore.getState().reset();
    useMeetingStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: true,
      wsState: 'connected',
      apiClient: null,
      lastWsError: null,
    });
    setClipboard(undefined);
  });

  afterEach(() => {
    setClipboard(undefined);
  });

  it('AC-1 无启用库时上传次数为 0，按既有约定尝试复制并只反馈一条成功信息', async () => {
    const writeText = vi.fn(async () => undefined);
    setClipboard({ writeText });
    const api = makeApiClient({
      listKnowledgeBases: vi.fn(async () => ({ items: [KB_DISABLED] })),
    });
    useConnectionStore.setState({ apiClient: api });

    render(<HistoryPage initialMeetingId="mtg_a" />);
    await clickDepositAndWaitForReady();

    await waitFor(() => expect(writeText).toHaveBeenCalledWith(SUMMARY_A.content_md));
    expect(api.uploadKbDocument).not.toHaveBeenCalled();
    expect(toastMock.info).toHaveBeenCalledTimes(1);
    expect(toastMock.info.mock.calls[0][0]).toContain('已复制纪要 Markdown 内容');
    expect(toastMock.success).not.toHaveBeenCalled();
    expect(toastMock.error).not.toHaveBeenCalled();
  });

  it('AC-1 有停用库时不把停用库当上传目标，改为尝试复制', async () => {
    const writeText = vi.fn(async () => undefined);
    setClipboard({ writeText });
    const api = makeApiClient({
      listKnowledgeBases: vi.fn(async () => ({ items: [KB_DISABLED, KB_ENABLED] })),
    });
    useConnectionStore.setState({ apiClient: api });

    render(<HistoryPage initialMeetingId="mtg_a" />);
    await clickDepositAndWaitForReady();

    await waitFor(() => expect(api.uploadKbDocument).toHaveBeenCalledTimes(1));
    expect(api.uploadKbDocument.mock.calls[0][0]).toBe('kb_enabled');
  });

  it('AC-1 剪贴板不可用时明确反馈不可用，不提示成功', async () => {
    setClipboard(undefined);
    const api = makeApiClient({
      listKnowledgeBases: vi.fn(async () => ({ items: [KB_DISABLED] })),
    });
    useConnectionStore.setState({ apiClient: api });

    render(<HistoryPage initialMeetingId="mtg_a" />);
    await clickDepositAndWaitForReady();

    await waitFor(() => expect(toastMock.error).toHaveBeenCalled());
    expect(String(toastMock.error.mock.calls[0][0])).toContain('剪贴板不可用');
    expect(toastMock.success).not.toHaveBeenCalled();
    expect(toastMock.info).not.toHaveBeenCalled();
    const dialog = await screen.findByTestId('history-deposit-failure-dialog');
    expect(within(dialog).getByTestId('history-deposit-manual-text')).toHaveValue(
      SUMMARY_A.content_md,
    );
  });

  it('AC-1 剪贴板拒绝时明确反馈被拒绝，不提示成功', async () => {
    const denied = new Error('clipboard blocked');
    denied.name = 'NotAllowedError';
    const writeText = vi.fn(async () => {
      throw denied;
    });
    setClipboard({ writeText });
    const api = makeApiClient({
      listKnowledgeBases: vi.fn(async () => ({ items: [KB_DISABLED] })),
    });
    useConnectionStore.setState({ apiClient: api });

    render(<HistoryPage initialMeetingId="mtg_a" />);
    await clickDepositAndWaitForReady();

    await waitFor(() => expect(toastMock.error).toHaveBeenCalled());
    expect(String(toastMock.error.mock.calls[0][0])).toContain('剪贴板访问被拒绝');
    expect(toastMock.success).not.toHaveBeenCalled();
    expect(toastMock.info).not.toHaveBeenCalled();
  });

  it('AC-1 上传成功要等 write 确认后才提示，且不同时报两种成功', async () => {
    const writeText = vi.fn(async () => undefined);
    setClipboard({ writeText });
    const uploadDeferred = deferred<typeof UPLOADED_DOC>();
    const upload = vi.fn((..._args: unknown[]) => uploadDeferred.promise);
    const api = makeApiClient({ uploadKbDocument: upload });
    useConnectionStore.setState({ apiClient: api });

    render(<HistoryPage initialMeetingId="mtg_a" />);
    await clickDepositAndWaitForReady();

    await waitFor(() => expect(upload).toHaveBeenCalledTimes(1));
    expect(toastMock.success).not.toHaveBeenCalled();
    expect(toastMock.info).not.toHaveBeenCalled();

    uploadDeferred.resolve(UPLOADED_DOC);
    await waitFor(() => expect(toastMock.success).toHaveBeenCalledTimes(1));
    expect(String(toastMock.success.mock.calls[0][0])).toContain('已将纪要沉淀至知识库「启用库」');
    expect(toastMock.info).not.toHaveBeenCalled();
    expect(writeText).not.toHaveBeenCalled();

    const uploadedFile = upload.mock.calls[0][1] as File;
    expect(uploadedFile.name).toBe('会员积分V3评审.md');
    expect(await readFileText(uploadedFile)).toBe(SUMMARY_A.content_md);
    expect(upload.mock.calls[0][0]).toBe('kb_enabled');
    expect(upload.mock.calls[0][2]).toBe('ask');
  });

  it('AC-1 临时知识库桩：上传成功后原文摘要、目标库与版本数一致', async () => {
    setClipboard(undefined);
    const tempKb = {
      docs: [{ filename: '会员积分V3评审.md', contentMd: '旧版正文', version: 'V1' }],
    };
    const upload = vi.fn(async (kbId: string, file: File, policy: string) => {
      expect(kbId).toBe('kb_enabled');
      expect(policy).toBe('ask');
      const text = await readFileText(file);
      tempKb.docs = [{ filename: file.name, contentMd: text, version: 'V1' }];
      return UPLOADED_DOC;
    });
    const api = makeApiClient({ uploadKbDocument: upload });
    useConnectionStore.setState({ apiClient: api });

    render(<HistoryPage initialMeetingId="mtg_a" />);
    await clickDepositAndWaitForReady();

    await waitFor(() => expect(toastMock.success).toHaveBeenCalledTimes(1));
    expect(tempKb.docs).toHaveLength(1);
    expect(tempKb.docs[0].contentMd).toBe(SUMMARY_A.content_md);
    expect(tempKb.docs[0].filename).toBe('会员积分V3评审.md');
    expect(tempKb.docs[0].version).toBe('V1');
  });

  it('AC-1 上传失败原因可见并给出手动选择；手动选择复制成功只报复制反馈', async () => {
    const writeText = vi.fn(async () => undefined);
    setClipboard({ writeText });
    const upload = vi.fn(async (..._args: unknown[]) => {
      throw new ApiClientError('文档解析失败：正文为空', 422, 'DOC_PARSE_FAILED');
    });
    const api = makeApiClient({ uploadKbDocument: upload });
    useConnectionStore.setState({ apiClient: api });

    render(<HistoryPage initialMeetingId="mtg_a" />);
    await clickDepositAndWaitForReady();

    const dialog = await screen.findByTestId('history-deposit-failure-dialog');
    expect(dialog).toHaveTextContent('DOC_PARSE_FAILED');
    expect(dialog).toHaveTextContent('文档解析失败：正文为空');
    expect(toastMock.success).not.toHaveBeenCalled();
    expect(toastMock.error).toHaveBeenCalled();
    expect(within(dialog).getByTestId('history-deposit-retry-btn')).toBeInTheDocument();
    expect(within(dialog).getByTestId('history-deposit-copy-btn')).toBeInTheDocument();
    expect(within(dialog).getByTestId('history-deposit-cancel-btn')).toBeInTheDocument();

    fireEvent.click(within(dialog).getByTestId('history-deposit-copy-btn'));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(SUMMARY_A.content_md));
    await waitFor(() => expect(toastMock.info).toHaveBeenCalledTimes(1));
    expect(toastMock.success).not.toHaveBeenCalled();
  });

  it('AC-1 上传失败后可手动选择重试并成功', async () => {
    setClipboard(undefined);
    const upload = vi
      .fn()
      .mockRejectedValueOnce(new ApiClientError('临时故障', 500, 'INTERNAL_ERROR'))
      .mockResolvedValueOnce(UPLOADED_DOC);
    const api = makeApiClient({ uploadKbDocument: upload });
    useConnectionStore.setState({ apiClient: api });

    render(<HistoryPage initialMeetingId="mtg_a" />);
    await clickDepositAndWaitForReady();

    const dialog = await screen.findByTestId('history-deposit-failure-dialog');
    fireEvent.click(within(dialog).getByTestId('history-deposit-retry-btn'));

    await waitFor(() => expect(upload).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(toastMock.success).toHaveBeenCalledTimes(1));
    expect(screen.queryByTestId('history-deposit-failure-dialog')).not.toBeInTheDocument();
  });

  it('AC-1 上传在飞时重复点击只上传一次', async () => {
    const uploadDeferred = deferred<typeof UPLOADED_DOC>();
    const upload = vi.fn((..._args: unknown[]) => uploadDeferred.promise);
    const api = makeApiClient({ uploadKbDocument: upload });
    useConnectionStore.setState({ apiClient: api });

    render(<HistoryPage initialMeetingId="mtg_a" />);
    const btn = await screen.findByTestId('history-deposit-kb-btn');
    fireEvent.click(btn);
    fireEvent.click(btn);
    await waitFor(() => expect(upload).toHaveBeenCalledTimes(1));
    expect(upload).toHaveBeenCalledTimes(1);
    uploadDeferred.resolve(UPLOADED_DOC);
    await waitFor(() => expect(toastMock.success).toHaveBeenCalledTimes(1));
  });

  it('AC-1 读取知识库列表失败时按既有约定尝试复制，不提示成功', async () => {
    const writeText = vi.fn(async () => undefined);
    setClipboard({ writeText });
    const api = makeApiClient({
      listKnowledgeBases: vi.fn(async () => {
        throw new Error('网络不可用');
      }),
    });
    useConnectionStore.setState({ apiClient: api });

    render(<HistoryPage initialMeetingId="mtg_a" />);
    await clickDepositAndWaitForReady();

    await waitFor(() => expect(writeText).toHaveBeenCalledWith(SUMMARY_A.content_md));
    expect(api.uploadKbDocument).not.toHaveBeenCalled();
    expect(toastMock.info).toHaveBeenCalledTimes(1);
    expect(toastMock.success).not.toHaveBeenCalled();
  });

  it('AC-1 单独点「复制」时剪贴板不可用/拒绝/成功分别反馈', async () => {
    const api = makeApiClient();
    useConnectionStore.setState({ apiClient: api });

    const { unmount } = render(<HistoryPage initialMeetingId="mtg_a" />);
    await screen.findByTestId('history-copy-summary-btn');
    fireEvent.click(screen.getByTestId('history-copy-summary-btn'));
    await waitFor(() => expect(toastMock.error).toHaveBeenCalled());
    expect(String(toastMock.error.mock.calls[0][0])).toContain('剪贴板不可用');
    expect(toastMock.success).not.toHaveBeenCalled();
    unmount();

    toastMock.error.mockClear();
    const denied = new Error('blocked');
    denied.name = 'NotAllowedError';
    setClipboard({ writeText: vi.fn(async () => { throw denied; }) });
    const second = render(<HistoryPage initialMeetingId="mtg_a" />);
    await screen.findByTestId('history-copy-summary-btn');
    fireEvent.click(screen.getByTestId('history-copy-summary-btn'));
    await waitFor(() => expect(toastMock.error).toHaveBeenCalled());
    expect(String(toastMock.error.mock.calls[0][0])).toContain('剪贴板访问被拒绝');
    expect(toastMock.success).not.toHaveBeenCalled();
    second.unmount();

    toastMock.error.mockClear();
    const writeText = vi.fn(async () => undefined);
    setClipboard({ writeText });
    render(<HistoryPage initialMeetingId="mtg_a" />);
    await screen.findByTestId('history-copy-summary-btn');
    fireEvent.click(screen.getByTestId('history-copy-summary-btn'));
    await waitFor(() => expect(toastMock.success).toHaveBeenCalledTimes(1));
    expect(String(toastMock.success.mock.calls[0][0])).toContain('已复制会议纪要到剪贴板');
    expect(writeText).toHaveBeenCalledWith(SUMMARY_A.content_md);
  });

  it('AC-2 保存期间切换历史会议：上传的标题与正文仍归属原会议', async () => {
    const listDeferred = deferred<{ items: (typeof KB_ENABLED)[] }>();
    const upload = vi.fn(async (..._args: unknown[]) => UPLOADED_DOC);
    const api = makeApiClient({
      listMeetings: vi.fn(async () => ({ items: [MEETING_A, MEETING_B], total: 2 })),
      listKnowledgeBases: vi.fn(() => listDeferred.promise),
      uploadKbDocument: upload,
    });
    useConnectionStore.setState({ apiClient: api });

    render(<HistoryPage initialMeetingId="mtg_a" />);
    await screen.findByTestId('history-deposit-kb-btn');
    expect(screen.getByTestId('history-selected-title')).toHaveTextContent('会员积分V3评审');

    fireEvent.click(screen.getByTestId('history-deposit-kb-btn'));
    await waitFor(() => expect(api.listKnowledgeBases).toHaveBeenCalledTimes(1));

    // Switch to another history meeting while the deposit call is still awaiting the KB list.
    const meetingB = screen.getByTestId('history-meeting-item-mtg_b');
    fireEvent.click(meetingB.querySelector('button') as HTMLButtonElement);
    await waitFor(() => expect(screen.getByTestId('history-selected-title')).toHaveTextContent('订单退款流程评审'));
    await screen.findByTestId('history-summary-preview');

    listDeferred.resolve({ items: [KB_ENABLED] });
    await waitFor(() => expect(upload).toHaveBeenCalledTimes(1));

    const uploadFile = upload.mock.calls[0][1] as File;
    expect(uploadFile.name).toBe('会员积分V3评审.md');
    expect(await readFileText(uploadFile)).toBe(SUMMARY_A.content_md);
    expect(await readFileText(uploadFile)).not.toBe(SUMMARY_B.content_md);
  });

  it('AC-2 上传在飞期间切换历史会议，提交的仍是原会议快照', async () => {
    const uploadDeferred = deferred<typeof UPLOADED_DOC>();
    const upload = vi.fn((..._args: unknown[]) => uploadDeferred.promise);
    const api = makeApiClient({
      listMeetings: vi.fn(async () => ({ items: [MEETING_A, MEETING_B], total: 2 })),
      uploadKbDocument: upload,
    });
    useConnectionStore.setState({ apiClient: api });

    render(<HistoryPage initialMeetingId="mtg_a" />);
    await screen.findByTestId('history-deposit-kb-btn');
    fireEvent.click(screen.getByTestId('history-deposit-kb-btn'));
    await waitFor(() => expect(upload).toHaveBeenCalledTimes(1));

    const meetingB = screen.getByTestId('history-meeting-item-mtg_b');
    fireEvent.click(meetingB.querySelector('button') as HTMLButtonElement);
    await waitFor(() => expect(screen.getByTestId('history-selected-title')).toHaveTextContent('订单退款流程评审'));

    uploadDeferred.resolve(UPLOADED_DOC);
    await waitFor(() => expect(toastMock.success).toHaveBeenCalledTimes(1));

    const uploadFile = upload.mock.calls[0][1] as File;
    expect(uploadFile.name).toBe('会员积分V3评审.md');
    expect(await readFileText(uploadFile)).toBe(SUMMARY_A.content_md);
  });
});

describe('Wave 21 M21-FE-005 B (CCR-021) — 同名询问 / 另存新版本 / 选择目标库', () => {
  const KB_SECOND = {
    ...KB_ENABLED,
    id: 'kb_second',
    name: '产品知识库 B',
    doc_count: 3,
  };

  beforeEach(() => {
    localStorage.clear();
    useSettingsStore.getState().reset();
    useMeetingStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: true,
      wsState: 'connected',
      apiClient: null,
      lastWsError: null,
    });
    setClipboard(undefined);
  });

  it('AC-3 存在同名文档（409 DOC_CONFLICT）时弹窗询问，取消则绝不覆盖', async () => {
    const upload = vi.fn(async (..._args: unknown[]) => {
      throw new ApiClientError('已存在同名文档', 409, 'DOC_CONFLICT', {
        existing_doc_id: 'doc_prd_1',
      });
    });
    const api = makeApiClient({ uploadKbDocument: upload });
    useConnectionStore.setState({ apiClient: api });

    render(<HistoryPage initialMeetingId="mtg_a" />);
    await clickDepositAndWaitForReady();

    const modal = await screen.findByTestId('upload-conflict-modal');
    expect(modal).toHaveTextContent('会员积分V3评审.md');
    expect(modal).toHaveTextContent('doc_prd_1');
    expect(toastMock.success).not.toHaveBeenCalled();

    fireEvent.click(within(modal).getByRole('button', { name: '取消上传' }));
    await waitFor(() =>
      expect(screen.queryByTestId('upload-conflict-modal')).not.toBeInTheDocument(),
    );
    expect(upload).toHaveBeenCalledTimes(1);
    expect(upload.mock.calls[0][2]).toBe('ask');
    expect(toastMock.success).not.toHaveBeenCalled();
  });

  it('AC-3 同名冲突选择「作为新版本保留」时传 keep_new_version 且不覆盖原文档', async () => {
    const upload = vi
      .fn()
      .mockRejectedValueOnce(
        new ApiClientError('同名会议或同名 PRD 已存在', 409, 'DOC_CONFLICT', {
          existing_doc_id: 'doc_old',
        }),
      )
      .mockResolvedValueOnce({ ...UPLOADED_DOC, id: 'doc_v2', filename: '会员积分V3评审_v2.md' });
    const api = makeApiClient({ uploadKbDocument: upload });
    useConnectionStore.setState({ apiClient: api });

    render(<HistoryPage initialMeetingId="mtg_a" />);
    await clickDepositAndWaitForReady();

    const modal = await screen.findByTestId('upload-conflict-modal');
    fireEvent.click(within(modal).getByRole('button', { name: '作为新版本保留' }));

    await waitFor(() => expect(upload).toHaveBeenCalledTimes(2));
    expect(upload.mock.calls[0][2]).toBe('ask');
    expect(upload.mock.calls[1][2]).toBe('keep_new_version');
    await waitFor(() => expect(toastMock.success).toHaveBeenCalledTimes(1));
  });

  it('AC-3 同名冲突明确选择「覆盖旧文档」时传 overwrite', async () => {
    const upload = vi
      .fn()
      .mockRejectedValueOnce(
        new ApiClientError('同名文档', 409, 'DOC_CONFLICT', { existing_doc_id: 'doc_old' }),
      )
      .mockResolvedValueOnce(UPLOADED_DOC);
    const api = makeApiClient({ uploadKbDocument: upload });
    useConnectionStore.setState({ apiClient: api });

    render(<HistoryPage initialMeetingId="mtg_a" />);
    await clickDepositAndWaitForReady();

    const modal = await screen.findByTestId('upload-conflict-modal');
    fireEvent.click(within(modal).getByRole('button', { name: '覆盖旧文档' }));

    await waitFor(() => expect(upload).toHaveBeenCalledTimes(2));
    expect(upload.mock.calls[1][2]).toBe('overwrite');
    await waitFor(() => expect(toastMock.success).toHaveBeenCalledTimes(1));
  });

  it('AC-3 文件名清洗后碰撞（A/B 与 A:B）同样触发 ask 冲突询问', async () => {
    const meetingSlash = { ...MEETING_A, id: 'mtg_slash', title: 'A/B评审' };
    const upload = vi.fn(async (_kbId: string, file: File, policy: string) => {
      expect(file.name).toBe('A_B评审.md');
      expect(policy).toBe('ask');
      throw new ApiClientError('清洗后同名碰撞', 409, 'DOC_CONFLICT', {
        existing_doc_id: 'doc_colon',
      });
    });
    const api = makeApiClient({
      listMeetings: vi.fn(async () => ({ items: [meetingSlash], total: 1 })),
      uploadKbDocument: upload,
    });
    useConnectionStore.setState({ apiClient: api });

    render(<HistoryPage initialMeetingId="mtg_slash" />);
    await clickDepositAndWaitForReady();

    const modal = await screen.findByTestId('upload-conflict-modal');
    expect(modal).toHaveTextContent('A_B评审.md');
    expect(modal).toHaveTextContent('doc_colon');
  });

  it('AC-3 存在多个启用知识库时先弹窗让用户选择目标库，不盲写首库', async () => {
    const upload = vi.fn(async (..._args: unknown[]) => ({ ...UPLOADED_DOC, kb_id: 'kb_second' }));
    const api = makeApiClient({
      listKnowledgeBases: vi.fn(async () => ({ items: [KB_ENABLED, KB_SECOND] })),
      uploadKbDocument: upload,
    });
    useConnectionStore.setState({ apiClient: api });

    render(<HistoryPage initialMeetingId="mtg_a" />);
    await clickDepositAndWaitForReady();

    const picker = await screen.findByTestId('history-deposit-target-kb-dialog');
    expect(upload).not.toHaveBeenCalled();

    const optionB = within(picker).getByTestId('history-deposit-target-option-kb_second');
    fireEvent.click(optionB.querySelector('input[type="radio"]') as HTMLInputElement);
    fireEvent.click(within(picker).getByTestId('history-deposit-target-confirm-btn'));

    await waitFor(() => expect(upload).toHaveBeenCalledTimes(1));
    expect(upload.mock.calls[0][0]).toBe('kb_second');
    expect(upload.mock.calls[0][2]).toBe('ask');
    await waitFor(() =>
      expect(toastMock.success).toHaveBeenCalledWith('已将纪要沉淀至知识库「产品知识库 B」'),
    );
    await waitFor(() => expect(screen.getByTestId('history-deposit-kb-btn')).not.toBeDisabled());
  });
});
