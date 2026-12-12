import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { HistoryPage } from '../src/pages/HistoryPage';
import { ApiClientError, type LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import type { CopilotBridgeApi } from '../src/types/bridge';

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

const MEETING = {
  id: 'mtg_1',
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

const SUMMARY_DOC = {
  meeting_id: 'mtg_1',
  content_md: '# 会议纪要：会员积分V3评审\n\n## 1. 会议信息\n- 主题：会员积分V3评审',
  model: 'mock-gpt',
  provider: 'mock',
  is_mock: true,
  used_map_reduce: false,
  created_at: '2026-11-21T10:11:00Z',
  updated_at: '2026-11-21T10:11:00Z',
};

const SUMMARY_ITEM_IDS = [
  'history-export-summary-md',
  'history-export-summary-docx',
  'history-export-summary-html',
  'history-export-summary-pdf',
] as const;

const TRANSCRIPT_ITEM_IDS = [
  'history-export-transcript-srt',
  'history-export-transcript-vtt',
  'history-export-transcript-txt',
  'history-export-transcript-md',
] as const;

function makeApiClient(overrides: Record<string, unknown> = {}): LocalCoreApiClient {
  return {
    listMeetings: vi.fn(async () => ({ items: [MEETING], total: 1 })),
    searchMeetings: vi.fn(async () => ({ query: '', items: [] })),
    deleteMeeting: vi.fn(),
    getMeetingUtterances: vi.fn(async () => []),
    getMeetingSegments: vi.fn(async () => []),
    getMeetingQas: vi.fn(async () => []),
    getMeetingSummary: vi.fn(async () => SUMMARY_DOC),
    updateMeetingSummary: vi.fn(),
    exportMeetingSummaryMarkdown: vi.fn(async () => ({
      content: '# 会议纪要：会员积分V3评审',
      filename: '会员积分V3评审-纪要.md',
      contentType: 'text/markdown; charset=utf-8',
    })),
    exportMeetingSummary: vi.fn(async (_meetingId: string, format: string) => ({
      blob: new Blob(['summary-bytes'], { type: 'application/octet-stream' }),
      filename: `会员积分V3评审-纪要.${format}`,
      contentType: 'application/octet-stream',
    })),
    exportMeetingSummaryHtml: vi.fn(async () => ({
      html: '<!doctype html><html><body><h1>会议纪要：会员积分V3评审</h1></body></html>',
      filename: '会员积分V3评审-纪要.html',
    })),
    exportMeetingTranscript: vi.fn(async (_meetingId: string, format: string) => ({
      blob: new Blob(['transcript-bytes'], { type: 'text/plain; charset=utf-8' }),
      filename: `会员积分V3评审-转写.${format}`,
      contentType: 'text/plain; charset=utf-8',
    })),
    ...overrides,
  } as unknown as LocalCoreApiClient;
}

async function openExportMenu() {
  fireEvent.keyDown(screen.getByTestId('history-export-menu-trigger'), { key: 'Enter' });
  return screen.findByTestId('history-export-menu');
}

describe('HistoryPage — Wave 16 export menu & local PDF print (M16-FE-001)', () => {
  const originalBridge = window.copilotBridge;
  const downloads: string[] = [];
  const createObjectURLMock = vi.fn(() => 'blob:mock-export-url');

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
    downloads.length = 0;
    URL.createObjectURL = createObjectURLMock;
    URL.revokeObjectURL = vi.fn();
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      downloads.push(this.download);
    });
  });

  afterEach(() => {
    window.copilotBridge = originalBridge;
  });

  it('keeps the default Markdown button behavior and lists all 8 export formats', async () => {
    const api = makeApiClient();
    useConnectionStore.setState({ apiClient: api });
    render(<HistoryPage />);

    const defaultBtn = await screen.findByTestId('history-export-summary-btn');
    expect(defaultBtn).toHaveTextContent('导出 Markdown');
    fireEvent.click(defaultBtn);

    await waitFor(() => {
      expect(api.exportMeetingSummaryMarkdown).toHaveBeenCalledWith('mtg_1');
    });
    expect(downloads).toEqual(['会员积分V3评审-纪要.md']);
    expect(api.exportMeetingSummary).not.toHaveBeenCalled();

    const menu = await openExportMenu();
    expect(menu).toBeInTheDocument();
    for (const id of [...SUMMARY_ITEM_IDS, ...TRANSCRIPT_ITEM_IDS]) {
      expect(screen.getByTestId(id)).toBeInTheDocument();
    }
    expect(screen.getByTestId('history-export-menu-trigger')).toHaveAttribute(
      'aria-label',
      '更多导出格式',
    );
  });

  it('downloads summary DOCX/HTML and transcript SRT/VTT/TXT/MD with meeting-title filenames', async () => {
    const api = makeApiClient();
    useConnectionStore.setState({ apiClient: api });
    render(<HistoryPage />);
    await screen.findByTestId('history-export-summary-btn');

    for (const format of ['docx', 'html'] as const) {
      await openExportMenu();
      fireEvent.click(screen.getByTestId(`history-export-summary-${format}`));
      await waitFor(() => {
        expect(api.exportMeetingSummary).toHaveBeenCalledWith('mtg_1', format);
      });
    }
    expect(downloads).toEqual(['会员积分V3评审-纪要.docx', '会员积分V3评审-纪要.html']);

    for (const format of ['srt', 'vtt', 'txt', 'md'] as const) {
      await openExportMenu();
      fireEvent.click(screen.getByTestId(`history-export-transcript-${format}`));
      await waitFor(() => {
        expect(api.exportMeetingTranscript).toHaveBeenCalledWith('mtg_1', format, 'all');
      });
    }
    expect(downloads).toEqual([
      '会员积分V3评审-纪要.docx',
      '会员积分V3评审-纪要.html',
      '会员积分V3评审-转写.srt',
      '会员积分V3评审-转写.vtt',
      '会员积分V3评审-转写.txt',
      '会员积分V3评审-转写.md',
    ]);
    expect(createObjectURLMock).toHaveBeenCalledTimes(6);
    expect(toastMock.error).not.toHaveBeenCalled();
  });

  it('prints PDF locally through copilotBridge and surfaces readable failures', async () => {
    const api = makeApiClient();
    useConnectionStore.setState({ apiClient: api });
    const exportSummaryPdf = vi.fn(
      async (): Promise<{ canceled: boolean; filePath?: string }> => ({
        canceled: false,
        filePath: 'C:\\Users\\me\\Documents\\会员积分V3评审-纪要.pdf',
      }),
    );
    window.copilotBridge = { exportSummaryPdf } as unknown as CopilotBridgeApi;
    render(<HistoryPage />);
    await screen.findByTestId('history-export-summary-btn');

    await openExportMenu();
    fireEvent.click(screen.getByTestId('history-export-summary-pdf'));

    await waitFor(() => {
      expect(api.exportMeetingSummaryHtml).toHaveBeenCalledWith('mtg_1');
    });
    expect(exportSummaryPdf).toHaveBeenCalledWith({
      html: '<!doctype html><html><body><h1>会议纪要：会员积分V3评审</h1></body></html>',
      suggestedFilename: '会员积分V3评审-纪要.pdf',
    });
    await waitFor(() => {
      expect(toastMock.success).toHaveBeenCalledWith(
        '已导出 PDF 纪要：会员积分V3评审-纪要.pdf',
      );
    });
    // PDF is printed locally: no browser download is triggered
    expect(downloads).toEqual([]);

    // IPC rejection -> readable message (Electron wrapper stripped)
    exportSummaryPdf.mockRejectedValueOnce(
      new Error(
        "Error invoking remote method 'copilot:export-summary-pdf': Error: 导出内容为空，无法生成 PDF",
      ),
    );
    await openExportMenu();
    fireEvent.click(screen.getByTestId('history-export-summary-pdf'));

    await waitFor(() => {
      expect(toastMock.error).toHaveBeenCalledWith('导出 PDF 失败：导出内容为空，无法生成 PDF');
    });
    expect(await screen.findByTestId('history-error-banner')).toHaveTextContent(
      '导出内容为空，无法生成 PDF',
    );

    // Canceled save dialog -> no success toast, no error
    toastMock.success.mockClear();
    exportSummaryPdf.mockResolvedValueOnce({ canceled: true });
    await openExportMenu();
    fireEvent.click(screen.getByTestId('history-export-summary-pdf'));
    await waitFor(() => {
      expect(exportSummaryPdf).toHaveBeenCalledTimes(3);
    });
    expect(toastMock.success).not.toHaveBeenCalled();

    // Bridge unavailable (e.g. plain browser) -> readable error, no API call
    delete window.copilotBridge;
    const htmlCallsBefore = (api.exportMeetingSummaryHtml as ReturnType<typeof vi.fn>).mock.calls
      .length;
    await openExportMenu();
    fireEvent.click(screen.getByTestId('history-export-summary-pdf'));
    await waitFor(() => {
      expect(toastMock.error).toHaveBeenCalledWith(
        '当前环境不支持本地 PDF 导出（仅桌面客户端可用）',
      );
    });
    expect(
      (api.exportMeetingSummaryHtml as ReturnType<typeof vi.fn>).mock.calls.length,
    ).toBe(htmlCallsBefore);
  });

  it('shows a readable error when transcript export fails with TRANSCRIPT_NOT_FOUND', async () => {
    const api = makeApiClient({
      exportMeetingTranscript: vi.fn(async () => {
        throw new ApiClientError('该会议没有可导出的转写', 404, 'TRANSCRIPT_NOT_FOUND');
      }),
    });
    useConnectionStore.setState({ apiClient: api });
    render(<HistoryPage />);
    await screen.findByTestId('history-export-summary-btn');

    await openExportMenu();
    fireEvent.click(screen.getByTestId('history-export-transcript-srt'));

    await waitFor(() => {
      expect(toastMock.error).toHaveBeenCalledWith(
        '导出失败：[TRANSCRIPT_NOT_FOUND] 该会议没有可导出的转写',
      );
    });
    expect(await screen.findByTestId('history-error-banner')).toHaveTextContent(
      '[TRANSCRIPT_NOT_FOUND] 该会议没有可导出的转写',
    );
    expect(downloads).toEqual([]);
  });

  it('disables summary items when no summary exists but keeps transcript export available', async () => {
    const api = makeApiClient({
      listMeetings: vi.fn(async () => ({
        items: [{ ...MEETING, has_summary: false }],
        total: 1,
      })),
      getMeetingSummary: vi.fn(async () => {
        throw new ApiClientError('该会议尚未生成纪要', 404, 'SUMMARY_NOT_FOUND');
      }),
    });
    useConnectionStore.setState({ apiClient: api });
    render(<HistoryPage />);
    await screen.findByTestId('history-header-generate-btn');

    await openExportMenu();
    for (const id of SUMMARY_ITEM_IDS) {
      expect(screen.getByTestId(id)).toHaveAttribute('data-disabled');
    }
    for (const id of TRANSCRIPT_ITEM_IDS) {
      expect(screen.getByTestId(id)).not.toHaveAttribute('data-disabled');
    }

    fireEvent.click(screen.getByTestId('history-export-transcript-vtt'));
    await waitFor(() => {
      expect(api.exportMeetingTranscript).toHaveBeenCalledWith('mtg_1', 'vtt', 'all');
    });
    expect(downloads).toEqual(['会员积分V3评审-转写.vtt']);
  });
});
