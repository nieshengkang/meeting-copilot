// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { FloatingOverlayView } from '../src/components/meeting/FloatingOverlayView';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import type { MeetingSegment, SegmentExplanation } from '../src/types/contract';

const SEGMENT_ID = 'seg_float';

function makeExplanation(overrides: Partial<SegmentExplanation> = {}): SegmentExplanation {
  return {
    segment_id: SEGMENT_ID,
    verbosity: 'standard',
    sections: {
      talk: '积分有效期从自然年清零改为滚动十二个月。',
      logic: '- 每笔积分单独记录获得与过期时间',
      relation: '对比历史 PRD 为规则修改 [#1]。',
      questions: '1. 存量积分怎么迁移？',
    },
    content_md: '### 🗣 他在说什么\n…',
    citations: [],
    model: 'mock-gpt',
    provider: 'mock',
    is_mock: true,
    used_fallback: false,
    latency_ms: 42,
    feedback: 0,
    error_message: null,
    ...overrides,
  };
}

function makeSegment(overrides: Partial<MeetingSegment> = {}): MeetingSegment {
  return {
    segment_id: SEGMENT_ID,
    meeting_id: 'mtg_float',
    seq_num: 1,
    speaker_id: 'spk_other',
    speaker_name: '他人',
    speaker_color: '#2563eb',
    start_ms: 1000,
    end_ms: 4000,
    raw_text: '这次积分过期改成滚动12个月，和V2的自然年清零不一样。',
    utterance_ids: ['utt_1'],
    is_merged: false,
    status: 'done',
    explanation: makeExplanation(),
    ...overrides,
  };
}

describe('M17-FE-001 floating overlay failure state', () => {
  const originalBridge = window.copilotBridge;
  let regenerateSpy: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    localStorage.clear();
    useSettingsStore.getState().reset();
    useMeetingStore.getState().reset();
    regenerateSpy = vi.fn(async () => ({ segment_id: SEGMENT_ID, status: 'streaming' }));
    useConnectionStore.setState({
      bridgeAvailable: true,
      wsState: 'connected',
      apiClient: { regenerateSegment: regenerateSpy } as unknown as LocalCoreApiClient,
      sendControl: vi.fn(),
    });
    useMeetingStore.setState({
      meetingId: 'mtg_float',
      hydratedMeetingId: 'mtg_float',
      meetingState: 'listening',
    });
  });

  afterEach(() => {
    window.copilotBridge = originalBridge;
  });

  it('renders a failed card with the error message and a regenerate entry, never "暂无" or a fake no-hit', async () => {
    useMeetingStore.setState({
      segments: [
        makeSegment({
          status: 'failed',
          explanation: makeExplanation({
            sections: { talk: '半截正文不应展示', logic: '', relation: '', questions: '' },
            content_md: '',
            error_message: '主备模型均超时',
          }),
        }),
      ],
    });

    render(<FloatingOverlayView />);

    const card = screen.getByTestId(`floating-segment-${SEGMENT_ID}`);
    expect(card).toHaveAttribute('data-failed', 'true');

    const alert = screen.getByTestId(`floating-segment-failed-${SEGMENT_ID}`);
    expect(alert).toHaveAttribute('role', 'alert');
    expect(alert).toHaveTextContent('主备模型均超时');
    expect(screen.queryByText('半截正文不应展示')).not.toBeInTheDocument();
    expect(screen.queryByText('暂无')).not.toBeInTheDocument();
    expect(screen.queryByText('知识库中未找到相关内容')).not.toBeInTheDocument();

    fireEvent.click(screen.getByTestId(`floating-failed-regenerate-${SEGMENT_ID}`));
    await waitFor(() => {
      expect(regenerateSpy).toHaveBeenCalledWith(SEGMENT_ID, undefined);
    });
    expect(useMeetingStore.getState().segments[0].status).toBe('streaming');
  });

  it('renders the regenerate failure notice on a restored card while keeping the previous explanation', async () => {
    useMeetingStore.setState({
      segments: [
        makeSegment({
          status: 'done',
          explanation: makeExplanation({ error_message: '备用模型也超时' }),
        }),
      ],
    });

    render(<FloatingOverlayView />);

    const notice = screen.getByTestId(`floating-regenerate-failed-${SEGMENT_ID}`);
    expect(notice).toHaveAttribute('role', 'alert');
    expect(notice).toHaveTextContent('重新生成失败');
    expect(notice).toHaveTextContent('备用模型也超时');
    expect(screen.getByTestId(`floating-segment-${SEGMENT_ID}`)).toHaveTextContent(
      '积分有效期从自然年清零改为滚动十二个月。',
    );

    fireEvent.click(screen.getByTestId(`floating-regenerate-retry-${SEGMENT_ID}`));
    await waitFor(() => {
      expect(regenerateSpy).toHaveBeenCalledWith(SEGMENT_ID, undefined);
    });
  });

  it('renders neither a failed card nor a notice on a healthy card', () => {
    useMeetingStore.setState({ segments: [makeSegment()] });

    render(<FloatingOverlayView />);

    expect(screen.queryByTestId(`floating-segment-failed-${SEGMENT_ID}`)).not.toBeInTheDocument();
    expect(
      screen.queryByTestId(`floating-regenerate-failed-${SEGMENT_ID}`),
    ).not.toBeInTheDocument();
    expect(screen.getByTestId(`floating-segment-${SEGMENT_ID}`)).toHaveTextContent(
      '积分有效期从自然年清零改为滚动十二个月。',
    );
  });
});
