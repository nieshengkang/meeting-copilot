import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  buildBriefReportMarkdown,
  estimateActionExtractWindowCount,
} from '../src/components/history/summaryHelpers';
import { HistoryPage } from '../src/pages/HistoryPage';
import { ApiClientError, LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import type { ActionItemRecord, MeetingSummaryDocument } from '../src/types/contract';

function jsonRes(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function makeItem(overrides: Partial<ActionItemRecord> = {}): ActionItemRecord {
  return {
    id: 'act_' + 'a'.repeat(32),
    meeting_id: 'mtg_1',
    title: '完成联调报告',
    owner_speaker_id: 's1',
    owner_name: '张三',
    due_text: '周五前',
    priority: 'high',
    status: 'open',
    source_utterance_id: 'utt_1',
    source_start_ms: 1000,
    evidence_quote: '张三周五前完成联调报告',
    evidence_status: 'verified',
    origin: 'ai',
    edited_by_user: false,
    model: 'qwen-plus',
    provider: 'dashscope',
    is_mock: false,
    created_at: '2026-12-25T10:00:00Z',
    updated_at: '2026-12-25T10:00:00Z',
    action_revision: 1,
    ...overrides,
  };
}

function makeSummary(overrides: Partial<MeetingSummaryDocument> = {}): MeetingSummaryDocument {
  return {
    meeting_id: 'mtg_1',
    content_md:
      '# 会议纪要\n\n## 1. 会议信息\n- 主题：风控\n\n## 2. 议题列表\n- 阈值讨论\n\n## 3. 核心结论\n- 超过 200ms 降级放行，大额转账 300ms 转人工，切流 10% 上限 500 条 P99 8ms\n\n## 4. 需求变更点\n\n## 5. 待确认问题\n- 暂无\n\n## 6. Action Items\n- [ ] 旧纪要里的待办不要重复拼接\n\n## 7. 风险与依赖\n- 暂无\n',
    model: 'qwen-plus',
    provider: 'dashscope',
    is_mock: false,
    used_map_reduce: false,
    template_id: 'prd_review',
    revision: 1,
    created_at: '2026-12-25T10:00:00Z',
    updated_at: '2026-12-25T10:00:00Z',
    ...overrides,
  };
}

describe('Wave 22 M22-FE-001 — apiClient action items & export', () => {
  const token = 'b'.repeat(64);
  const baseUrl = 'http://127.0.0.1:54321';

  it('calls all 7 action-item endpoints with X-MC-Token and parses Content-Disposition filenames', async () => {
    const calls: Array<{ url: string; method: string; headers: Headers; body: unknown }> = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? 'GET';
      const headers = new Headers(init?.headers);
      const body = init?.body ? JSON.parse(String(init.body)) : undefined;
      calls.push({ url, method, headers, body });

      if (url.includes('/action-items/export')) {
        const isCsv = url.includes('format=csv');
        return new Response(isCsv ? '\ufeff会议名称\r\n' : '# 行动项清单\n', {
          status: 200,
          headers: {
            'Content-Type': isCsv ? 'text/csv; charset=utf-8' : 'text/markdown; charset=utf-8',
            'Content-Disposition': isCsv
              ? "attachment; filename=\"action-items.csv\"; filename*=UTF-8''%E5%BE%85%E5%8A%9E.csv"
              : 'attachment; filename="action-items.md"',
          },
        });
      }
      if (url.includes('/extract')) {
        return jsonRes({
          meeting_id: 'mtg_1',
          action_revision: 2,
          outcome: 'updated',
          extracted_count: 1,
          kept_count: 0,
          is_mock: false,
          items: [makeItem({ action_revision: 2 })],
        });
      }
      if (method === 'DELETE') {
        return jsonRes({ deleted: true, id: 'act_' + 'a'.repeat(32), action_revision: 3 });
      }
      if (method === 'GET' && url.includes('/meetings/mtg_1/action-items')) {
        return jsonRes({ meeting_id: 'mtg_1', action_revision: 1, items: [makeItem()] });
      }
      if (method === 'GET' && url.includes('/api/v1/action-items')) {
        return jsonRes({
          items: [{ ...makeItem(), meeting_title: '周评审', started_at: '2026-12-25T10:00:00Z', source_mode: 'live' }],
          total: 1,
        });
      }
      return jsonRes(makeItem(), method === 'POST' ? 201 : 200);
    });

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });

    await client.getMeetingActionItems('mtg_1');
    await client.extractMeetingActionItems('mtg_1', {
      request_id: '11111111-1111-4111-8111-111111111111',
      expected_revision: 0,
      replace_mode: 'replace_all',
      confirm_replace: true,
    });
    await client.createMeetingActionItem('mtg_1', {
      request_id: '22222222-2222-4222-8222-222222222222',
      expected_revision: 1,
      title: '手工待办',
    });
    await client.listActionItems({ status: 'open', owner: '张三', q: '报告', limit: 50, offset: 0 });
    const csvExport = await client.exportActionItems({ format: 'csv', status: 'all' });
    expect(csvExport.filename).toBe('待办.csv');
    const mdExport = await client.exportActionItems({ format: 'md' });
    expect(mdExport.filename).toBe('action-items.md');
    await client.updateActionItem('act_' + 'a'.repeat(32), { expected_revision: 2, status: 'done' });
    await client.deleteActionItem('act_' + 'a'.repeat(32), 2);

    expect(calls).toHaveLength(8);
    for (const c of calls) {
      expect(c.headers.get('X-MC-Token')).toBe(token);
    }
    expect(calls[1].body).toEqual({
      request_id: '11111111-1111-4111-8111-111111111111',
      expected_revision: 0,
      replace_mode: 'replace_all',
      confirm_replace: true,
    });
    expect(calls[7].url).toContain('expected_revision=2');
  });
});

describe('Wave 22 M22-FE-001 — brief report & heuristic deletion', () => {
  it('strips old Action Items H2 across templates, separates verified/unverified, and refuses unsaved drafts', () => {
    const unsaved = buildBriefReportMarkdown({
      meetingTitle: '测试',
      sourceMode: 'live',
      summary: makeSummary(),
      actionItems: [makeItem()],
      hasUnsavedDraft: true,
    });
    expect(unsaved.ok).toBe(false);

    const built = buildBriefReportMarkdown({
      meetingTitle: '测试',
      sourceMode: 'replay',
      summary: makeSummary(),
      actionItems: [
        makeItem({ id: 'act_1', title: '已定位任务', evidence_status: 'verified', status: 'open' }),
        makeItem({ id: 'act_2', title: '待核对任务', evidence_status: 'unverified', status: 'open' }),
        makeItem({ id: 'act_3', title: '已完成任务', status: 'done' }),
      ],
      hasUnsavedDraft: false,
    });
    expect(built.ok).toBe(true);
    if (built.ok) {
      expect(built.text).not.toContain('旧纪要里的待办不要重复拼接');
      expect(built.text).toContain('### 原文已定位');
      expect(built.text).toContain('### 待核对');
      expect(built.text).toContain('已定位任务');
      expect(built.text).toContain('待核对任务');
      expect(built.text).not.toContain('已完成任务');
      expect(built.text).toContain('回放会议');
    }
  });

  it('estimates windows against 6,000-char budget', () => {
    expect(estimateActionExtractWindowCount([])).toBe(0);
    expect(estimateActionExtractWindowCount([{ text: '短句' }])).toBe(1);
    const huge = Array.from({ length: 25 }, () => ({ text: '长'.repeat(5000) }));
    expect(estimateActionExtractWindowCount(huge)).toBeGreaterThan(20);
  });
});

describe('Wave 22 M22-FE-001 — HistoryPage UI, templates CAS, 5th tab & 51+ cross-page jump', () => {
  beforeEach(() => {
    localStorage.clear();
    useSettingsStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: true,
      wsState: 'connected',
      apiClient: null,
      lastWsError: null,
    });
  });

  it('deletes keyword heuristic, guards dirty draft & 409 conflict, shows pre-extract disclosure, and jumps across 51+ meetings', async () => {
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText: vi.fn(async () => undefined) },
    });

    const summaryDoc = makeSummary({ revision: 2 });
    const updateSummarySpy = vi.fn(async () => {
      throw new ApiClientError('stale revision', 409, 'SUMMARY_CONFLICT', {
        reason: 'stale_revision',
        current_revision: 3,
      });
    });
    const generateSummarySpy = vi.fn(async () =>
      makeSummary({ template_id: 'weekly_sync', revision: 3, content_md: '## 1. 会议信息\n- ok\n' }),
    );
    const extractSpy = vi.fn(async () => ({
      meeting_id: 'mtg_1',
      action_revision: 2,
      outcome: 'updated' as const,
      extracted_count: 1,
      kept_count: 0,
      is_mock: true,
      items: [makeItem({ action_revision: 2, is_mock: true })],
    }));

    const apiClient = {
      listMeetings: vi.fn(async () => ({
        items: [
          {
            id: 'mtg_1',
            title: '风控评审会',
            status: 'ended',
            source_mode: 'live',
            started_at: '2026-12-25T10:00:00Z',
            ended_at: '2026-12-25T10:30:00Z',
            duration_s: 1800,
            speaker_count: 2,
            utterance_count: 2,
            segment_count: 0,
            has_summary: true,
          },
        ],
        total: 60,
      })),
      getMeetingUtterances: vi.fn(async (mid: string) =>
        mid === 'mtg_page2_55'
          ? [
              {
                utterance_id: 'utt_deep_55',
                meeting_id: 'mtg_page2_55',
                speaker_id: 's1',
                speaker_name: '李四',
                speaker_color: '#2563eb',
                channel: 'loopback' as const,
                text: '第 55 场会议里的目标原句',
                start_ms: 5000,
                end_ms: 7000,
                created_at: '2026-12-01T10:00:00Z',
              },
            ]
          : [
              {
                utterance_id: 'utt_1',
                meeting_id: 'mtg_1',
                speaker_id: 's1',
                speaker_name: '张三',
                speaker_color: '#2563eb',
                channel: 'loopback' as const,
                text: '张三周五前完成联调报告',
                start_ms: 1000,
                end_ms: 3000,
                created_at: '2026-12-25T10:00:00Z',
              },
            ],
      ),
      getMeetingSegments: vi.fn(async () => []),
      getMeetingQas: vi.fn(async () => []),
      getMeetingSummary: vi.fn(async (mid: string) => (mid === 'mtg_1' ? summaryDoc : Promise.reject(new ApiClientError('not found', 404, 'SUMMARY_NOT_FOUND')))),
      getMeetingActionItems: vi.fn(async () => ({
        meeting_id: 'mtg_1',
        action_revision: 1,
        items: [makeItem({ id: 'act_v', evidence_status: 'verified' }), makeItem({ id: 'act_u', title: '待核对事项', evidence_status: 'unverified', source_utterance_id: null, evidence_quote: '' })],
      })),
      updateMeetingSummary: updateSummarySpy,
      generateMeetingSummary: generateSummarySpy,
      extractMeetingActionItems: extractSpy,
      listActionItems: vi.fn(async () => ({
        items: [
          {
            ...makeItem({
              id: 'act_55',
              meeting_id: 'mtg_page2_55',
              title: '跨页会议待办',
              source_utterance_id: 'utt_deep_55',
            }),
            meeting_title: '第 55 场历史会议',
            started_at: '2026-12-01T10:00:00Z',
            source_mode: 'live',
          },
        ],
        total: 1,
      })),
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient });
    render(<HistoryPage />);

    // 1. Deleted keyword heuristic (HistoryPage.tsx:926-941) — MUST NOT synthesize V2.1/V2.3/Redis lines!
    await waitFor(() => expect(screen.getByTestId('history-summary-preview')).toBeInTheDocument());
    expect(screen.getByTestId('summary-revision-badge')).toHaveTextContent('v2');
    expect(screen.getByTestId('history-summary-preview').textContent).not.toContain('沿用 V2.1 核心下单');
    expect(screen.getByTestId('history-summary-preview').textContent).not.toContain('V2.3 新增管控');
    expect(screen.getByTestId('history-summary-preview').textContent).not.toContain('Redis 单租户上限');

    // 2. PUT 409 SUMMARY_CONFLICT preserves user draft and displays conflict banner.
    fireEvent.click(screen.getByTestId('edit-summary-btn'));
    const editor = screen.getByTestId('history-summary-editor');
    fireEvent.change(editor, { target: { value: '人工草稿必须保留' } });
    fireEvent.click(screen.getByTestId('history-save-summary-btn'));
    await waitFor(() => expect(screen.getByTestId('history-summary-conflict-banner')).toBeInTheDocument());
    expect(editor).toHaveValue('人工草稿必须保留');
    expect(updateSummarySpy).toHaveBeenCalledWith('mtg_1', {
      content_md: '人工草稿必须保留',
      expected_revision: 2,
    });

    // 3. Switch template triggers overwrite dialog with dirty-draft warning.
    fireEvent.click(screen.getByTestId('history-regenerate-summary-btn'));
    await waitFor(() => expect(screen.getByTestId('summary-overwrite-dialog')).toBeInTheDocument());
    expect(screen.getByTestId('summary-dirty-draft-warning')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('summary-confirm-overwrite-checkbox'));
    fireEvent.click(screen.getByTestId('summary-confirm-overwrite-btn'));
    await waitFor(() => expect(generateSummarySpy).toHaveBeenCalled());

    // 4. 5th tab「行动项」shows strict evidence badges & pre-extract disclosure modal.
    fireEvent.click(screen.getByTestId('history-tab-actions'));
    await waitFor(() => expect(screen.getByTestId('meeting-action-items-panel')).toBeInTheDocument());
    expect(within(screen.getByTestId('action-item-evidence-act_v')).getByText('原文已定位')).toBeInTheDocument();
    expect(within(screen.getByTestId('action-item-evidence-act_u')).getByText('待核对')).toBeInTheDocument();
    expect(screen.getByTestId('meeting-action-items-panel').textContent).not.toContain('承诺已确认');

    fireEvent.click(screen.getByTestId('action-items-extract-btn'));
    await waitFor(() => expect(screen.getByTestId('action-extract-disclosure-dialog')).toBeInTheDocument());
    expect(screen.getByTestId('extract-window-count')).toHaveTextContent('1');
    expect(screen.getByTestId('extract-target-model').textContent?.length).toBeGreaterThan(0);
    fireEvent.click(screen.getByTestId('confirm-extract-submit-btn'));
    await waitFor(() => expect(extractSpy).toHaveBeenCalled());

    // 5. Cross-meeting action items view jumps cleanly to meeting #55 (outside page 1) and highlights utterance.
    fireEvent.click(screen.getByTestId('history-sidebar-mode-actions'));
    await waitFor(() => expect(screen.getByTestId('cross-meeting-action-items-view')).toBeInTheDocument());
    fireEvent.click(screen.getByTestId('cross-jump-act_55'));
    await waitFor(() => expect(screen.getByTestId('history-utterance-utt_deep_55')).toBeInTheDocument());
    expect(screen.getByTestId('history-utterance-utt_deep_55')).toHaveAttribute('data-highlighted', 'true');
  }, 15000);
});
