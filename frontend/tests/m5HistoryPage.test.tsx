import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { HistoryPage } from '../src/pages/HistoryPage';
import { MeetingPage } from '../src/pages/MeetingPage';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';

describe('HistoryPage & Post-Meeting Summary Modal (M5 AC-2 & AC-3)', () => {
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
  });

  it('renders meeting list, runs cross-meeting search to jump to hit, edits/copies/exports summary, and deletes with confirmation', async () => {
    const createObjectURLMock = vi.fn(() => 'blob:mock-summary-url');
    const revokeObjectURLMock = vi.fn();
    URL.createObjectURL = createObjectURLMock;
    URL.revokeObjectURL = revokeObjectURLMock;
    const anchorClickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => undefined);

    const listMeetingsSpy = vi.fn(async () => ({
      items: [
        {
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
        },
        {
          id: 'mtg_2',
          title: '订单退款流程评审',
          status: 'ended',
          source_mode: 'mock',
          started_at: '2026-11-20T09:00:00Z',
          ended_at: '2026-11-20T09:15:00Z',
          duration_s: 900,
          speaker_count: 3,
          utterance_count: 4,
          segment_count: 2,
          has_summary: false,
        },
      ],
      total: 2,
    }));

    const searchMeetingsSpy = vi.fn(async () => ({
      query: '滚动12个月',
      items: [
        {
          meeting_id: 'mtg_1',
          meeting_title: '会员积分V3评审',
          started_at: '2026-11-21T10:00:00Z',
          hit_type: 'explanation' as const,
          utterance_id: null,
          segment_id: 'seg_1',
          speaker_name: '产品-张三',
          start_ms: 15_000,
          snippet: '...积分过期策略调整为滚动12个月...',
        },
      ],
    }));

    const updateSummarySpy = vi.fn(async (_id: string, payload: { content_md: string; expected_revision: number }) => ({
      meeting_id: 'mtg_1',
      content_md: payload.content_md,
      model: 'mock-gpt',
      provider: 'mock',
      is_mock: true,
      used_map_reduce: true,
      template_id: 'prd_review',
      revision: payload.expected_revision + 1,
      created_at: '2026-11-21T10:11:00Z',
      updated_at: '2026-11-21T10:15:00Z',
    }));

    const exportSummarySpy = vi.fn(async () => ({
      content: '# 会议纪要：会员积分V3评审\n\n## 1. 会议信息\n- 已人工修订',
      filename: '会员积分V3评审-纪要.md',
      contentType: 'text/markdown; charset=utf-8',
    }));

    const deleteMeetingSpy = vi.fn(async (id: string) => ({
      deleted: true,
      meeting_id: id,
    }));

    const mockApiClient = {
      listMeetings: listMeetingsSpy,
      searchMeetings: searchMeetingsSpy,
      deleteMeeting: deleteMeetingSpy,
      getMeetingUtterances: vi.fn(async () => [
        {
          utterance_id: 'utt_1',
          meeting_id: 'mtg_1',
          speaker_id: 'spk_other',
          speaker_name: '产品-张三',
          speaker_color: '#2563eb',
          channel: 'loopback' as const,
          text: '积分改为滚动12个月过期。',
          start_ms: 15_000,
          end_ms: 18_000,
          is_mock: true,
        },
      ]),
      getMeetingSegments: vi.fn(async () => [
        {
          segment_id: 'seg_1',
          meeting_id: 'mtg_1',
          seq_num: 1,
          speaker_id: 'spk_other',
          speaker_name: '产品-张三',
          speaker_color: '#2563eb',
          start_ms: 15_000,
          end_ms: 18_000,
          raw_text: '积分改为滚动12个月过期。',
          utterance_ids: ['utt_1'],
          is_merged: false,
          status: 'done' as const,
          explanation: {
            segment_id: 'seg_1',
            verbosity: 'standard' as const,
            sections: {
              talk: '每笔积分满12个月独立过期。',
              logic: '- 记录获取与过期时间',
              relation: '相对V2自然年清零有变更。',
              questions: '1. 老积分如何过渡？',
            },
            content_md: '',
            citations: [],
            model: 'mock-gpt',
            provider: 'mock',
            is_mock: true,
            used_fallback: false,
            latency_ms: 25,
            feedback: 0 as const,
          },
        },
      ]),
      getMeetingQas: vi.fn(async () => [
        {
          ask_id: 'ask_1',
          meeting_id: 'mtg_1',
          question: '老积分怎么办？',
          answer_md: '需确认迁移方案。',
          citations: [],
          is_mock: true,
          status: 'done' as const,
        },
      ]),
      getMeetingSummary: vi.fn(async () => ({
        meeting_id: 'mtg_1',
        content_md: '# 会议纪要：会员积分V3评审\n\n## 1. 会议信息\n- 主题：会员积分V3评审',
        model: 'mock-gpt',
        provider: 'mock',
        is_mock: true,
        used_map_reduce: true,
        template_id: 'prd_review',
        revision: 1,
        created_at: '2026-11-21T10:11:00Z',
        updated_at: '2026-11-21T10:11:00Z',
      })),
      updateMeetingSummary: updateSummarySpy,
      exportMeetingSummaryMarkdown: exportSummarySpy,
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApiClient });

    render(<HistoryPage />);

    // 1. Wait for meeting list to render with summary badge
    const item1 = await screen.findByTestId('history-meeting-item-mtg_1');
    expect(item1).toHaveTextContent('会员积分V3评审');
    expect(within(item1).getByTestId('summary-badge-mtg_1')).toHaveTextContent('已有纪要');

    // 2. Run cross-meeting full-text search & click explanation hit -> jumps to explain tab & highlights seg_1
    fireEvent.change(screen.getByTestId('history-search-input'), {
      target: { value: '滚动12个月' },
    });
    fireEvent.click(screen.getByTestId('history-search-btn'));

    const hitBtn = await screen.findByTestId('search-hit-0');
    expect(hitBtn).toHaveTextContent('人话解释');
    expect(hitBtn).toHaveTextContent('滚动12个月');
    fireEvent.click(hitBtn);

    const highlightedSeg = await screen.findByTestId('history-segment-seg_1');
    expect(highlightedSeg).toHaveAttribute('data-highlighted', 'true');

    // 3. Switch to QA tab and verify QA item renders
    fireEvent.click(screen.getByTestId('history-tab-qa'));
    expect(await screen.findByTestId('history-qa-ask_1')).toHaveTextContent('老积分怎么办？');

    // 4. Switch to Summary tab -> verify MockModeBadge, Map-Reduce badge, Edit + Save, Export .md
    fireEvent.click(screen.getByTestId('history-tab-summary'));
    expect(await screen.findByTestId('history-summary-preview')).toHaveTextContent(
      '会议纪要：会员积分V3评审',
    );
    expect(screen.getByTestId('summary-map-reduce-badge')).toHaveTextContent('Map-Reduce');
    expect(screen.getByTestId('mock-mode-badge')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('edit-summary-btn'));
    const editor = screen.getByTestId('history-summary-editor');
    fireEvent.change(editor, {
      target: { value: '# 会议纪要：会员积分V3评审\n\n## 1. 会议信息\n- 已人工修订' },
    });
    fireEvent.click(screen.getByTestId('history-save-summary-btn'));

    await waitFor(() => {
      expect(updateSummarySpy).toHaveBeenCalledWith('mtg_1', {
        content_md: '# 会议纪要：会员积分V3评审\n\n## 1. 会议信息\n- 已人工修订',
        expected_revision: 1,
      });
    });

    fireEvent.click(screen.getByTestId('history-export-summary-btn'));
    await waitFor(() => {
      expect(exportSummarySpy).toHaveBeenCalledWith('mtg_1');
    });
    expect(createObjectURLMock).toHaveBeenCalledTimes(1);

    // 5. Clear embedded search to return to meeting list, then delete second meeting with Radix Dialog confirmation
    fireEvent.click(screen.getByTestId('history-clear-search-btn'));
    fireEvent.click(await screen.findByTestId('delete-meeting-btn-mtg_2'));
    fireEvent.click(await screen.findByTestId('confirm-delete-meeting-btn-mtg_2'));
    await waitFor(() => {
      expect(deleteMeetingSpy).toHaveBeenCalledWith('mtg_2');
    });
    expect(screen.queryByTestId('history-meeting-item-mtg_2')).not.toBeInTheDocument();
    anchorClickSpy.mockRestore();
  });

  it('opens post-meeting summary modal on Stop in MeetingPage, generates summary, and navigates to History Summary tab', async () => {
    const sendControlSpy = vi.fn();
    const generateSummarySpy = vi.fn(async () => ({
      meeting_id: 'mtg_live_99',
      content_md: '# 会议纪要',
      model: 'mock-gpt',
      provider: 'mock',
      is_mock: true,
      used_map_reduce: false,
      template_id: 'prd_review',
      revision: 1,
      created_at: '2026-11-21T12:00:00Z',
      updated_at: '2026-11-21T12:00:00Z',
    }));
    const onNavigateToHistory = vi.fn();

    const mockApiClient = {
      // M21-INT-001：结束需按会议 ID 核验 ended 后才生成
      getCurrentMeeting: vi.fn(async () => ({
        meeting: { id: 'mtg_live_99', title: 'V3 积分评审', status: 'ended', source_mode: 'mock' },
      })),
      generateMeetingSummary: generateSummarySpy,
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({
      apiClient: mockApiClient,
      sendControl: sendControlSpy,
      wsState: 'connected',
    });
    useMeetingStore.setState({
      meetingId: 'mtg_live_99',
      hydratedMeetingId: 'mtg_live_99',
      meetingTitle: 'V3 积分评审',
      meetingState: 'listening',
    });

    render(<MeetingPage onNavigateToHistory={onNavigateToHistory} />);

    fireEvent.click(screen.getByTestId('meeting-stop-btn'));
    expect(sendControlSpy).not.toHaveBeenCalledWith('stop');
    expect(screen.getByTestId('stop-meeting-confirm-modal')).toHaveTextContent(
      '结束当前会议？',
    );

    fireEvent.click(screen.getByTestId('confirm-stop-meeting-btn'));
    expect(sendControlSpy).toHaveBeenCalledWith('stop');
    // M21-INT-001：stop 后先等权威 status idle，再按会议 ID 核验 ended，然后才生成
    act(() => {
      useMeetingStore.getState().handleStatusEvent({
        state: 'idle',
        backend_ready: true,
        ws_connected: true,
        audio_levels: { loopback: 0, mic: 0 },
        error: null,
      });
    });
    await waitFor(() => {
      expect(generateSummarySpy).toHaveBeenCalledWith('mtg_live_99');
    });

    const summaryPill = await screen.findByTestId('background-summary-pill');
    await waitFor(() => {
      expect(summaryPill).toHaveTextContent('会议纪要已生成 · 立即查看');
    });

    fireEvent.click(summaryPill);
    expect(onNavigateToHistory).toHaveBeenCalledWith('mtg_live_99', 'summary');
  });
});
