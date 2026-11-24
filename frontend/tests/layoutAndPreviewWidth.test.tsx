import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DocumentPreviewDrawer } from '../src/components/kb/DocumentPreviewDrawer';
import { HistoryPage } from '../src/pages/HistoryPage';
import { KnowledgeBasePage } from '../src/pages/KnowledgeBasePage';
import { SettingsPage } from '../src/pages/SettingsPage';
import { UsageOverviewPage } from '../src/pages/UsageOverviewPage';
import { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useKbStore } from '../src/stores/kbStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import { DEFAULT_APP_SETTINGS, type KbDocumentPreviewResponse } from '../src/types/contract';

function jsonRes(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('Full-Width Workspace Layouts & 65% Document Preview Drawer', () => {
  beforeEach(() => {
    localStorage.clear();
    useKbStore.getState().reset();
    useSettingsStore.getState().reset();
    useMeetingStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: false,
      wsState: 'connected',
      apiClient: null,
      lastWsError: null,
    });
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('KnowledgeBasePage stretches workspace content full-width without centered max-w constraints', () => {
    render(<KnowledgeBasePage />);
    const container = screen.getByTestId('kb-content-container');
    expect(container.className).toContain('w-full');
    expect(container.className).not.toContain('max-w-5xl');
    expect(container.className).not.toContain('mx-auto');
  });

  it('HistoryPage stretches detail body full-width without centered max-w constraints', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/v1/meetings?') || url.endsWith('/api/v1/meetings')) {
        return jsonRes({
          items: [
            {
              id: 'mtg_layout_1',
              title: '布局核对会议',
              status: 'ended',
              source_mode: 'mock',
              started_at: '2026-11-24T09:00:00Z',
              ended_at: '2026-11-24T09:10:00Z',
              duration_s: 600,
              speaker_count: 1,
              utterance_count: 0,
              segment_count: 0,
              has_summary: false,
            },
          ],
          total: 1,
        });
      }
      if (url.includes('/summary')) {
        return jsonRes({ error: { code: 'NOT_FOUND', message: 'not found' } }, 404);
      }
      return jsonRes({ items: [] });
    });

    useConnectionStore.setState({
      apiClient: new LocalCoreApiClient({
        baseUrl: 'http://127.0.0.1:54321',
        token: 't'.repeat(64),
        fetchFn: fetchMock,
      }),
    });

    render(<HistoryPage />);
    const container = await screen.findByTestId('history-content-container');
    expect(container.className).toContain('w-full');
    expect(container.className).not.toContain('max-w-4xl');
    expect(container.className).not.toContain('mx-auto');
  });

  it('SettingsPage uses edge-to-edge sidebar and full-width detail workspace matching KB & History', () => {
    render(<SettingsPage />);

    const page = screen.getByTestId('settings-page');
    expect(page.className).toContain('w-full');
    expect(page.className).not.toContain('max-w-6xl');
    expect(page.className).not.toContain('mx-auto');

    const sidebar = screen.getByTestId('settings-sidebar');
    expect(sidebar.className).toContain('bg-surface');
    expect(sidebar.className).toContain('md:border-r');

    const content = screen.getByTestId('settings-content-container');
    expect(content.className).toContain('w-full');
    expect(content.className).not.toContain('max-w-3xl');
  });

  it('UsageOverviewPage uses edge-to-edge full-width layout without centered max-w-5xl gutters', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/v1/usage/summary')) {
        return jsonRes({
          meeting: null,
          total: {
            meeting_count: 2,
            asr_duration_s: 120,
            llm_input_tokens: 1000,
            llm_output_tokens: 400,
            embedding_tokens: 200,
            estimated_cost_cny: 0.01,
            has_mock_usage: false,
          },
        });
      }
      return jsonRes(DEFAULT_APP_SETTINGS);
    });

    useConnectionStore.setState({
      apiClient: new LocalCoreApiClient({
        baseUrl: 'http://127.0.0.1:54321',
        token: 't'.repeat(64),
        fetchFn: fetchMock,
      }),
    });

    render(<UsageOverviewPage />);

    const page = screen.getByTestId('usage-overview-page');
    expect(page.className).toContain('w-full');
    expect(page.className).not.toContain('max-w-5xl');
    expect(page.className).not.toContain('mx-auto');

    const content = screen.getByTestId('usage-content-container');
    expect(content.className).toContain('w-full');
    await waitFor(() => {
      expect(screen.getByTestId('usage-total-card')).toHaveTextContent('共 2 场会议');
    });
  });

  it('DocumentPreviewDrawer opens at 65vw width without default max-w-md constraint', () => {
    const previewData: KbDocumentPreviewResponse = {
      document: {
        id: 'doc_1',
        kb_id: 'default',
        filename: '信用业务V2.3.docx',
        version: 'V2.3.0',
        file_ext: '.docx',
        file_size: 1024 * 1024,
        status: 'ready',
        error_message: '',
        chunk_count: 1,
        enabled: true,
        created_at: '2026-11-24T08:00:00Z',
        updated_at: '2026-11-24T09:00:00Z',
      },
      content_md: '# 需求说明书',
      chunks: [
        {
          id: 'chk_1',
          chunk_index: 0,
          heading_path: '正文',
          content: '| 时间 | 版本号 | 描述 |\n| --- | --- | --- |\n| 2026.10.23 | V2.3.0 | 融资融券 |',
          char_count: 42,
        },
      ],
    };

    render(
      <DocumentPreviewDrawer
        open
        loading={false}
        data={previewData}
        highlightChunkId={null}
        error={null}
        onClose={vi.fn()}
      />,
    );

    const drawer = screen.getByTestId('document-preview-drawer');
    expect(drawer.className).toContain('sm:w-[65vw]');
    expect(drawer.className).toContain('max-w-none');
    expect(drawer.className).not.toContain('max-w-md');
    expect(drawer.className).not.toContain('max-w-2xl');
  });
});
