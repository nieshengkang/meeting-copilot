import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  HighlightedTermText,
  splitTextByTerms,
} from '../src/components/meeting/HighlightedTermText';
import { KnowledgeBasePage } from '../src/pages/KnowledgeBasePage';
import { MeetingPage } from '../src/pages/MeetingPage';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useKbStore } from '../src/stores/kbStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import type { KbTermItem } from '../src/types/contract';

const SAMPLE_TERM: KbTermItem = {
  id: 'term_roll_12',
  kb_id: 'default',
  term: '滚动12个月',
  definition: '每笔积分自获得之日起满 12 个月后独立过期',
  source_chunk_id: 'chk_1',
  source_doc_id: 'doc_1',
  source_doc_name: '会员积分PRD-V2.docx',
  source_heading_path: '3.2 过期规则',
  created_at: '2026-11-21T00:00:00Z',
  updated_at: '2026-11-21T00:00:00Z',
};

describe('Glossary Tab & In-Meeting Term Highlighting (M5 AC-4)', () => {
  beforeEach(() => {
    localStorage.clear();
    useKbStore.getState().reset();
    useMeetingStore.getState().reset();
    useSettingsStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: true,
      wsState: 'connected',
      apiClient: null,
      lastWsError: null,
    });
  });

  it('splits text longest-match-first safely without dangerouslySetInnerHTML and displays tooltip on hover/focus', () => {
    const terms: KbTermItem[] = [
      { ...SAMPLE_TERM, id: 't_short', term: '12个月', definition: '一年' },
      SAMPLE_TERM,
    ];
    const parts = splitTextByTerms('这次改成滚动12个月过期。', terms);
    expect(parts).toHaveLength(3);
    expect(parts[1]).toMatchObject({
      type: 'term',
      value: '滚动12个月',
      termItem: SAMPLE_TERM,
    });

    render(<HighlightedTermText text="这次改成滚动12个月过期。" activeTerms={terms} />);
    const badge = screen.getByTestId('term-highlight-term_roll_12');
    expect(badge).toHaveTextContent('滚动12个月');
    expect(screen.queryByTestId('term-tooltip-term_roll_12')).not.toBeInTheDocument();

    // Hover opens tooltip with definition and source
    fireEvent.mouseEnter(badge.parentElement!);
    const tooltip = screen.getByTestId('term-tooltip-term_roll_12');
    expect(tooltip).toHaveTextContent('每笔积分自获得之日起满 12 个月后独立过期');
    expect(tooltip).toHaveTextContent('会员积分PRD-V2.docx › 3.2 过期规则');

    fireEvent.mouseLeave(badge.parentElement!);
    expect(screen.queryByTestId('term-tooltip-term_roll_12')).not.toBeInTheDocument();

    // Keyboard focus also opens tooltip
    fireEvent.focus(badge);
    expect(screen.getByTestId('term-tooltip-term_roll_12')).toBeInTheDocument();
  });

  it('supports KnowledgeBasePage Glossary tab: auto-extract, add, edit, and delete terms', async () => {
    const extractSpy = vi.fn(async () => ({
      kb_id: 'default',
      extracted_count: 1,
      skipped_count: 0,
      is_mock: true,
      items: [SAMPLE_TERM],
    }));
    const createSpy = vi.fn(async (_kbId: string, payload: { term: string; definition: string }) => ({
      id: 'term_manual_1',
      kb_id: 'default',
      term: payload.term,
      definition: payload.definition,
      source_chunk_id: null,
      source_doc_id: null,
      source_doc_name: null,
      source_heading_path: null,
      created_at: '2026-11-21T01:00:00Z',
      updated_at: '2026-11-21T01:00:00Z',
    }));
    const updateSpy = vi.fn(async (termId: string, payload: { term?: string; definition?: string }) => ({
      ...SAMPLE_TERM,
      id: termId,
      term: payload.term ?? SAMPLE_TERM.term,
      definition: payload.definition ?? SAMPLE_TERM.definition,
    }));
    const deleteSpy = vi.fn(async (termId: string) => ({
      deleted: true,
      term_id: termId,
    }));

    const mockApiClient = {
      listKnowledgeBases: vi.fn(async () => ({
        items: [
          {
            id: 'default',
            name: '默认知识库',
            description: '核心业务 PRD',
            enabled: true,
            doc_count: 1,
            chunk_count: 4,
            embedding_provider: 'mock',
            embedding_model: 'mock-embed',
            embedding_dim: 64,
            needs_reindex: false,
            created_at: '2026-11-21T00:00:00Z',
            updated_at: '2026-11-21T00:00:00Z',
          },
        ],
        active_embedding: { provider: 'mock', model: 'mock-embed', is_mock: true },
      })),
      listKbDocuments: vi.fn(async () => []),
      listKbTerms: vi.fn(async () => ({ kb_id: 'default', items: [] })),
      extractKbTerms: extractSpy,
      createKbTerm: createSpy,
      updateTerm: updateSpy,
      deleteTerm: deleteSpy,
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApiClient });

    render(<KnowledgeBasePage />);

    // Switch to 3rd tab: 术语表
    const glossaryTabBtn = await screen.findByTestId('kb-tab-glossary');
    fireEvent.click(glossaryTabBtn);
    expect(await screen.findByTestId('glossary-tab-panel')).toBeInTheDocument();

    // 1. Review the target and confirm before extracting any term
    fireEvent.click(screen.getByTestId('extract-terms-btn'));
    expect(extractSpy).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog')).toHaveTextContent('正文摘录');
    fireEvent.click(screen.getByRole('button', { name: '取消' }));
    expect(extractSpy).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('extract-terms-btn'));
    fireEvent.click(screen.getByTestId('confirm-extract-terms-btn'));
    await waitFor(() => {
      expect(extractSpy).toHaveBeenCalledWith('default');
    });
    const row = await screen.findByTestId('term-row-term_roll_12');
    expect(row).toHaveTextContent('滚动12个月');
    expect(within(row).getByTestId('term-source-term_roll_12')).toHaveTextContent(
      '会员积分PRD-V2.docx › 3.2 过期规则',
    );

    // 2. Manual add term via Radix Dialog
    fireEvent.click(screen.getByTestId('open-add-term-dialog-btn'));
    fireEvent.change(await screen.findByTestId('add-term-name-input'), {
      target: { value: '自然年清零' },
    });
    fireEvent.change(screen.getByTestId('add-term-definition-input'), {
      target: { value: '每年12月31日统一失效' },
    });
    fireEvent.click(screen.getByTestId('add-term-submit-btn'));
    await waitFor(() => {
      expect(createSpy).toHaveBeenCalledWith('default', {
        term: '自然年清零',
        definition: '每年12月31日统一失效',
      });
    });
    expect(await screen.findByTestId('term-row-term_manual_1')).toHaveTextContent('自然年清零');

    // 3. Edit extracted term via Radix Dialog
    fireEvent.click(screen.getByTestId('edit-term-btn-term_roll_12'));
    fireEvent.change(await screen.findByTestId('edit-term-def-term_roll_12'), {
      target: { value: '修订后的滚动12个月释义' },
    });
    fireEvent.click(screen.getByTestId('save-term-btn-term_roll_12'));
    await waitFor(() => {
      expect(updateSpy).toHaveBeenCalledWith('term_roll_12', {
        term: '滚动12个月',
        definition: '修订后的滚动12个月释义',
      });
    });

    // 4. Delete manual term
    fireEvent.click(screen.getByTestId('delete-term-btn-term_manual_1'));
    await waitFor(() => {
      expect(deleteSpy).toHaveBeenCalledWith('term_manual_1');
    });
    expect(screen.queryByTestId('term-row-term_manual_1')).not.toBeInTheDocument();
  });

  it('highlights active terms in MeetingPage TranscriptPanel and ExplainCardStream with hover definition', async () => {
    const mockApiClient = {
      getCurrentMeeting: vi.fn(async () => ({ meeting: null })),
      getActiveTerms: vi.fn(async () => ({
        items: [SAMPLE_TERM],
        hotwords: ['滚动12个月'],
      })),
    } as unknown as LocalCoreApiClient;

    useConnectionStore.setState({ apiClient: mockApiClient });
    useMeetingStore.setState({
      meetingId: 'mtg_hl_1',
      hydratedMeetingId: 'mtg_hl_1',
      meetingState: 'listening',
      utterances: [
        {
          utterance_id: 'utt_hl_1',
          meeting_id: 'mtg_hl_1',
          speaker_id: 'spk_other',
          speaker_name: '他人',
          speaker_color: '#2563eb',
          channel: 'loopback',
          text: '积分改为滚动12个月过期。',
          start_ms: 1000,
          end_ms: 3000,
          is_mock: true,
        },
      ],
      segments: [
        {
          segment_id: 'seg_hl_1',
          meeting_id: 'mtg_hl_1',
          seq_num: 1,
          speaker_id: 'spk_other',
          speaker_name: '他人',
          speaker_color: '#2563eb',
          start_ms: 1000,
          end_ms: 3000,
          raw_text: '积分改为滚动12个月过期。',
          utterance_ids: ['utt_hl_1'],
          is_merged: false,
          status: 'done',
          explanation: {
            segment_id: 'seg_hl_1',
            verbosity: 'standard',
            sections: {
              talk: '采用滚动12个月方式计算过期。',
              logic: '- 每笔独立计时',
              relation: '无',
              questions: '1. 老积分如何迁移？',
            },
            content_md: '',
            citations: [],
            model: 'mock-gpt',
            provider: 'mock',
            is_mock: true,
            used_fallback: false,
            latency_ms: 20,
            feedback: 0,
          },
        },
      ],
    });

    render(<MeetingPage />);

    const highlights = await screen.findAllByTestId('term-highlight-term_roll_12');
    // Appears in both TranscriptPanel and ExplainCardStream
    expect(highlights.length).toBeGreaterThanOrEqual(2);

    fireEvent.mouseEnter(highlights[0].parentElement!);
    expect(screen.getByTestId('term-tooltip-term_roll_12')).toHaveTextContent(
      '每笔积分自获得之日起满 12 个月后独立过期',
    );
  });
});
