import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ExplainCardStream } from '../src/components/meeting/ExplainCardStream';
import { RightContextPanel } from '../src/components/meeting/RightContextPanel';
import { useMeetingStore } from '../src/stores/meetingStore';
import type { MeetingQaItem, MeetingSegment } from '../src/types/contract';

describe('Wave 21 M21-INT-002 — 区分知识库故障与正常无结果', () => {
  it('WS error 携带 kb_search / KB_REINDEX_REQUIRED 时标为失败并保留显式重建提示', () => {
    useMeetingStore.getState().reset();
    const seg: MeetingSegment = {
      segment_id: 'seg_kb_err',
      meeting_id: 'mtg_1',
      seq_num: 1,
      speaker_id: 'spk_other',
      speaker_name: '他人',
      speaker_color: '#2563eb',
      start_ms: 0,
      end_ms: 2000,
      raw_text: '请对比历史退款条款。',
      utterance_ids: ['u1'],
      is_merged: false,
      status: 'streaming',
      explanation: null,
    };
    useMeetingStore.setState({ meetingId: 'mtg_1', segments: [seg] });
    useMeetingStore.getState().handleWsError({
      code: 'KB_REINDEX_REQUIRED',
      message: '知识库向量索引需重建，请前往「知识库」页面执行「重建索引」后重试。',
      segment_id: 'seg_kb_err',
      attempt: 1,
      source: 'kb_search',
      kb_fault_kind: 'reindex_required',
    });

    const updated = useMeetingStore.getState().segments[0];
    expect(updated.status).toBe('failed');
    expect(updated.explanation?.error_message).toContain('重建索引');
    expect(updated.explanation?.sections.relation).not.toContain('知识库中未找到相关内容');

    render(
      <ExplainCardStream
        segments={[updated]}
        utterances={[]}
        verbosity="standard"
        explainingNow={false}
        regeneratingSegmentIds={{}}
        feedbackSubmittingIds={{}}
        canTriggerExplain={false}
        onChangeVerbosity={vi.fn()}
        onExplainNow={vi.fn()}
        onRegenerate={vi.fn()}
        onFeedback={vi.fn()}
        onAskSegment={vi.fn()}
        onClickCitation={vi.fn()}
      />,
    );
    expect(screen.getByTestId('segment-failed-seg_kb_err')).toHaveTextContent('重建索引');
    expect(screen.getByTestId('segment-kb-reindex-hint-seg_kb_err')).toBeInTheDocument();
  });

  it('追问遇 KB 故障时显示显式告警，不再显示（暂无回答）', () => {
    const failedQa: MeetingQaItem = {
      ask_id: 'ask_kb_err',
      meeting_id: 'mtg_1',
      segment_id: null,
      selected_text: null,
      question: '退款几天到账？',
      answer_md: '',
      citations: [],
      model: 'stub',
      provider: 'stub',
      is_mock: false,
      status: 'failed',
      error_message: '知识库检索超时，请检查网络或服务状态后重试。',
      created_at: '2026-12-23T06:00:00Z',
    };

    render(
      <RightContextPanel
        activeTab="ask"
        qas={[failedQa]}
        preview={{ loading: false, docId: null, highlightChunkId: null, data: null, error: null }}
        onChangeTab={vi.fn()}
        onClickCitation={vi.fn()}
      />,
    );

    const alert = screen.getByTestId('qa-failed-ask_kb_err');
    expect(alert).toHaveTextContent('知识库检索超时');
    expect(screen.queryByText('（暂无回答）')).not.toBeInTheDocument();
  });
});
