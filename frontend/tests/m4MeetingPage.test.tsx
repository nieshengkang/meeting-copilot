import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MeetingPage } from '../src/pages/MeetingPage';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useKbStore } from '../src/stores/kbStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';

describe('MeetingPage (M4 four-block explain cards, citation click-through highlight, follow-up ask & KB selector)', () => {
  beforeEach(() => {
    localStorage.clear();
    useSettingsStore.getState().reset();
    useKbStore.getState().reset();
    useMeetingStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: true,
      wsState: 'connected',
      serverStatus: {
        state: 'idle',
        backend_ready: true,
        ws_connected: true,
        audio_levels: { loopback: 0.0, mic: 0.0 },
        error: null,
      },
      heartbeatLatencyMs: 10,
      lastWsError: null,
      eventLog: [],
      apiClient: null,
    });
  });

  it('renders 4-block explanation card, merged & fallback badges, switches verbosity to concise, and opens highlighted PRD chunk on citation click', async () => {
    const scrollIntoViewMock = vi.fn();
    Element.prototype.scrollIntoView = scrollIntoViewMock;

    const getDocumentDetailSpy = vi.fn(async () => ({
      document: {
        id: 'doc_points_v2',
        kb_id: 'default',
        filename: '01-PRD-Meeting-Copilot-v1.0.md',
        version: 'V1.0',
        file_ext: '.md',
        file_size: 2048,
        status: 'ready' as const,
        error_message: '',
        chunk_count: 2,
        enabled: true,
        created_at: '2026-11-21T00:00:00Z',
        updated_at: '2026-11-21T00:00:00Z',
      },
      content_md: '# 积分体系 V2\n## 3.2 过期策略\nV2 规定积分按自然年清零。',
      chunks: [
        {
          id: 'chk_intro',
          chunk_index: 0,
          heading_path: '积分体系 V2 › 1. 概述',
          content: '积分体系背景介绍。',
          char_count: 9,
        },
        {
          id: 'chk_expire',
          chunk_index: 1,
          heading_path: '积分体系 V2 › 3. 规则 › 3.2 过期策略',
          content: 'V2 规定积分按**自然年清零**。',
          char_count: 16,
        },
      ],
    }));

    const feedbackSpy = vi.fn(async () => ({
      segment_id: 'seg_1',
      feedback: 1 as const,
    }));
    const regenerateSpy = vi.fn(async () => ({
      segment_id: 'seg_1',
      status: 'streaming' as const,
    }));
    const explainNowSpy = vi.fn(async () => ({
      segment_id: 'seg_2',
      meeting_id: 'mtg_1',
      is_merged: false,
      status: 'pending' as const,
    }));

    const mockApiClient = {
      getCurrentMeeting: vi.fn(async () => ({ meeting: null })),
      getDocumentDetail: getDocumentDetailSpy,
      submitSegmentFeedback: feedbackSpy,
      regenerateSegment: regenerateSpy,
      explainNow: explainNowSpy,
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApiClient });
    useMeetingStore.setState({
      meetingId: 'mtg_1',
      hydratedMeetingId: 'mtg_1',
      meetingState: 'listening',
      utterances: [
        {
          utterance_id: 'utt_1',
          meeting_id: 'mtg_1',
          speaker_id: 'spk_other',
          speaker_name: '产品-张三',
          speaker_color: '#2563eb',
          channel: 'loopback',
          text: '这次积分过期改成滚动12个月，和V2的自然年清零不一样。',
          start_ms: 1000,
          end_ms: 3500,
          is_mock: true,
        },
      ],
      segments: [
        {
          segment_id: 'seg_1',
          meeting_id: 'mtg_1',
          seq_num: 1,
          speaker_id: 'spk_other',
          speaker_name: '产品-张三',
          speaker_color: '#2563eb',
          start_ms: 1000,
          end_ms: 3500,
          raw_text: '这次积分过期改成滚动12个月，和V2的自然年清零不一样。',
          utterance_ids: ['utt_1'],
          is_merged: true,
          status: 'done',
          explanation: {
            segment_id: 'seg_1',
            verbosity: 'standard',
            sections: {
              talk: '积分有效期从每年底统一清零，改成每笔积分从获得之日起满12个月过期。',
              logic: '- 每笔积分需独立记录获取时间与过期时间\n- 抵扣时优先消耗最早过期的积分',
              relation: '对比历史 PRD 为规则修改：原规定为自然年清零 [#1]。',
              questions: '1. 存量老积分如何迁移？\n2. 退款退回的积分过期时间怎么算？',
            },
            content_md: '### 🗣 他在说什么\n...',
            citations: [
              {
                citation_index: 1,
                chunk_id: 'chk_expire',
                doc_id: 'doc_points_v2',
                kb_id: 'default',
                doc_name: '01-PRD-Meeting-Copilot-v1.0.md',
                version: 'V1.0',
                heading_path: '积分体系 V2 › 3. 规则 › 3.2 过期策略',
                snippet: 'V2 规定积分按自然年清零...',
                score: 0.0325,
              },
            ],
            model: 'mock-gpt',
            provider: 'mock',
            is_mock: true,
            used_fallback: true,
            latency_ms: 45,
            feedback: 0,
            error_message: null,
          },
        },
      ],
    });

    render(<MeetingPage />);

    // 1. Verify 4 blocks in standard mode + badges (合并解释, 备用模型, MockModeBadge)
    const card = screen.getByTestId('segment-card-seg_1');
    expect(within(card).getByTestId('merged-badge-seg_1')).toHaveTextContent('合并解释');
    expect(within(card).getByTestId('fallback-badge-seg_1')).toHaveTextContent('备用模型');
    expect(within(card).getByTestId('segment-section-talk-seg_1')).toHaveTextContent(
      '积分有效期从每年底统一清零',
    );
    expect(within(card).getByTestId('segment-section-logic-seg_1')).toHaveTextContent(
      '每笔积分需独立记录获取时间与过期时间',
    );
    expect(within(card).getByTestId('segment-section-relation-seg_1')).toHaveTextContent(
      '对比历史 PRD 为规则修改',
    );
    expect(within(card).getByTestId('segment-section-questions-seg_1')).toHaveTextContent(
      '存量老积分如何迁移',
    );

    // 2. Expand associated raw transcript sentences
    fireEvent.click(screen.getByTestId('toggle-raw-transcript-seg_1'));
    expect(screen.getByTestId('segment-raw-transcript-seg_1')).toHaveTextContent(
      '这次积分过期改成滚动12个月，和V2的自然年清零不一样。',
    );

    // 3. Click citation capsule -> calls getDocumentDetail & opens right PRD preview with highlighted chunk
    const citationBtn = screen.getByTestId('citation-capsule-seg_1-chk_expire');
    expect(citationBtn).toHaveTextContent(
      '01-PRD-Meeting-Copilot-v1.0.md · 积分体系 V2 › 3. 规则 › 3.2 过期策略',
    );
    fireEvent.click(citationBtn);

    await waitFor(() => {
      expect(getDocumentDetailSpy).toHaveBeenCalledWith('doc_points_v2');
    });

    const previewPanel = await screen.findByTestId('right-prd-preview-panel');
    const highlightedChunk = await within(previewPanel).findByTestId(
      'preview-chunk-chk_expire',
    );
    expect(highlightedChunk).toHaveAttribute('data-highlighted', 'true');
    expect(within(highlightedChunk).getByTestId('highlighted-chunk-badge')).toHaveTextContent(
      '命中片段',
    );
    expect(scrollIntoViewMock).toHaveBeenCalled();

    const nonHighlightedChunk = within(previewPanel).getByTestId('preview-chunk-chk_intro');
    expect(nonHighlightedChunk).toHaveAttribute('data-highlighted', 'false');

    // 4. Switch verbosity to concise -> only talk and questions blocks are shown
    fireEvent.click(screen.getByTestId('verbosity-btn-concise'));
    expect(screen.getByTestId('segment-section-talk-seg_1')).toBeInTheDocument();
    expect(screen.getByTestId('segment-section-questions-seg_1')).toBeInTheDocument();
    expect(screen.queryByTestId('segment-section-logic-seg_1')).not.toBeInTheDocument();
    expect(screen.queryByTestId('segment-section-relation-seg_1')).not.toBeInTheDocument();

    // 5. Card actions: Like 👍, Explain Now, Regenerate
    fireEvent.click(screen.getByTestId('feedback-up-seg_1'));
    await waitFor(() => {
      expect(feedbackSpy).toHaveBeenCalledWith('seg_1', 1);
    });

    fireEvent.click(screen.getByTestId('explain-now-btn'));
    await waitFor(() => {
      expect(explainNowSpy).toHaveBeenCalledWith('mtg_1', undefined);
    });

    fireEvent.click(screen.getByTestId('regenerate-explain-seg_1'));
    await waitFor(() => {
      expect(regenerateSpy).toHaveBeenCalledWith('seg_1', { verbosity: 'concise' });
    });
  });

  it('supports follow-up ask via segment card, 3 preset quick question capsules, Ctrl+Shift+Q shortcut, and top KB multi-selector', async () => {
    const askSpy = vi.fn(async (_mtgId: string, payload: { question: string; selected_text?: string; segment_id?: string }) => ({
      ask_id: 'ask_live_1',
      meeting_id: 'mtg_1',
      segment_id: payload.segment_id ?? null,
      selected_text: payload.selected_text ?? null,
      question: payload.question,
      status: 'streaming' as const,
      is_mock: true,
    }));
    const sendControlSpy = vi.fn();

    const mockApiClient = {
      getCurrentMeeting: vi.fn(async () => ({ meeting: null })),
      listKnowledgeBases: vi.fn(async () => ({
        items: [
          {
            id: 'default',
            name: '默认知识库',
            description: '',
            enabled: true,
            doc_count: 1,
            chunk_count: 3,
            embedding_provider: 'mock',
            embedding_model: 'mock-embed',
            embedding_dim: 64,
            needs_reindex: false,
            created_at: '',
            updated_at: '',
          },
          {
            id: 'kb_points',
            name: '积分专项库',
            description: '',
            enabled: true,
            doc_count: 2,
            chunk_count: 8,
            embedding_provider: 'mock',
            embedding_model: 'mock-embed',
            embedding_dim: 64,
            needs_reindex: false,
            created_at: '',
            updated_at: '',
          },
        ],
        active_embedding: { provider: 'mock', model: 'mock-embed', is_mock: true },
      })),
      askMeetingQuestion: askSpy,
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({
      apiClient: mockApiClient,
      sendControl: sendControlSpy,
    });
    useMeetingStore.setState({
      meetingId: 'mtg_1',
      hydratedMeetingId: 'mtg_1',
      meetingState: 'idle',
      privacyConsentAccepted: true,
      segments: [
        {
          segment_id: 'seg_1',
          meeting_id: 'mtg_1',
          seq_num: 1,
          speaker_id: 'spk_other',
          speaker_name: '他人',
          speaker_color: '#2563eb',
          start_ms: 0,
          end_ms: 2000,
          raw_text: '积分改为滚动12个月过期。',
          utterance_ids: ['utt_1'],
          is_merged: false,
          status: 'done',
          explanation: null,
        },
      ],
    });

    render(<MeetingPage />);

    // 1. Open top KB Popover selector and select kb_points
    await waitFor(() => {
      expect(screen.getByTestId('meeting-kb-selector')).toHaveTextContent('知识库 (2)');
    });
    fireEvent.click(screen.getByTestId('meeting-kb-selector'));
    const kbPointsOption = await screen.findByTestId('meeting-kb-option-kb_points');
    fireEvent.click(kbPointsOption);
    expect(kbPointsOption).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByTestId('meeting-kb-selector')).toHaveTextContent('知识库 (1)');

    fireEvent.click(screen.getByRole('button', { name: '完成' }));
    expect(screen.queryByTestId('meeting-kb-popover')).not.toBeInTheDocument();

    // Click top-bar Start listening -> includes selected kb_ids: ['kb_points']
    fireEvent.click(screen.getByTestId('meeting-start-btn'));
    expect(sendControlSpy).toHaveBeenCalledWith('start', {
      mic_enabled: true,
      kb_ids: ['kb_points'],
    });

    // 2. Ctrl+Shift+Q focuses the bottom ask input
    const askInput = screen.getByTestId('bottom-ask-input');
    fireEvent.keyDown(window, { key: 'Q', ctrlKey: true, shiftKey: true });
    expect(document.activeElement).toBe(askInput);

    // 3. Click "追问" on segment card -> sets active context pill, then click preset capsule "和老逻辑有啥区别"
    fireEvent.click(screen.getByTestId('ask-segment-seg_1'));
    expect(screen.getByTestId('ask-active-context-pill')).toHaveTextContent(
      '积分改为滚动12个月过期。',
    );

    const capsule1 = screen.getByTestId('quick-ask-capsule-1');
    expect(capsule1).toHaveTextContent('和老逻辑有啥区别');
    fireEvent.click(capsule1);

    await waitFor(() => {
      expect(askSpy).toHaveBeenCalledWith('mtg_1', {
        question: '和老逻辑有啥区别',
        segment_id: 'seg_1',
      });
    });

    // 4. Stream ask.delta and ask.done into right column conversation view
    act(() => {
      useMeetingStore.getState().handleAskDelta({
        ask_id: 'ask_live_1',
        meeting_id: 'mtg_1',
        citation_policy: 'checked_v1',
        delta: '老逻辑是每年12月31日统一清零，新逻辑是按获取日滚动12个月。',
        is_mock: true,
      });
    });

    expect(screen.getByTestId('qa-answer-ask_live_1')).toHaveTextContent(
      '老逻辑是每年12月31日统一清零，新逻辑是按获取日滚动12个月。',
    );
  });
});
