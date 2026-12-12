// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ExplainCardStream } from '../src/components/meeting/ExplainCardStream';
import { TooltipProvider } from '../src/components/ui';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import { useMeetingStore } from '../src/stores/meetingStore';
import type { MeetingSegment, SegmentExplanation } from '../src/types/contract';

const SEGMENT_ID = 'seg_w17_fail';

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
    meeting_id: 'mtg_w17',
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

function seedDoneSegment(): void {
  const store = useMeetingStore.getState();
  store.handleSegmentCreated({
    segment_id: SEGMENT_ID,
    meeting_id: 'mtg_w17',
    seq_num: 1,
    speaker_id: 'spk_other',
    speaker_name: '他人',
    speaker_color: '#2563eb',
    start_ms: 1000,
    end_ms: 4000,
    raw_text: '这次积分过期改成滚动12个月，和V2的自然年清零不一样。',
    utterance_ids: ['utt_1'],
    is_merged: false,
    status: 'streaming',
  });
  store.handleExplainDone({
    segment_id: SEGMENT_ID,
    meeting_id: 'mtg_w17',
    verbosity: 'standard',
    sections: makeExplanation().sections,
    content_md: '### 🗣 他在说什么\n…',
    citations: [],
    model: 'mock-gpt',
    provider: 'mock',
    is_mock: true,
    used_fallback: false,
    latency_ms: 42,
  });
}

function makeApiClient(
  regenerateSegment: (segmentId: string, payload?: unknown) => Promise<unknown>,
): LocalCoreApiClient {
  return { regenerateSegment: vi.fn(regenerateSegment) } as unknown as LocalCoreApiClient;
}

describe('M17-FE-001 streaming explain failure state (store)', () => {
  beforeEach(() => {
    localStorage.clear();
    useMeetingStore.getState().reset();
  });

  it('clears half-streamed sections when the first explain fails (no regenerate snapshot)', () => {
    const store = useMeetingStore.getState();
    store.handleSegmentCreated({
      segment_id: SEGMENT_ID,
      meeting_id: 'mtg_w17',
      seq_num: 1,
      speaker_id: 'spk_other',
      speaker_name: '他人',
      speaker_color: '#2563eb',
      start_ms: 1000,
      end_ms: 4000,
      raw_text: '这次积分过期改成滚动12个月。',
      utterance_ids: ['utt_1'],
      is_merged: false,
      status: 'streaming',
    });
    store.handleExplainDelta({
      segment_id: SEGMENT_ID,
      meeting_id: 'mtg_w17',
      section: 'talk',
      delta: '半截正文',
      is_mock: true,
    });
    store.handleExplainDelta({
      segment_id: SEGMENT_ID,
      meeting_id: 'mtg_w17',
      section: 'logic',
      delta: '- 半截逻辑',
      is_mock: true,
    });

    useMeetingStore.getState().handleWsError({
      code: 'EXPLAIN_TIMEOUT',
      message: '主备模型均超时',
      segment_id: SEGMENT_ID,
    });

    const state = useMeetingStore.getState();
    const seg = state.segments[0];
    expect(state.lastError).toBe('[EXPLAIN_TIMEOUT] 主备模型均超时');
    expect(seg.status).toBe('failed');
    expect(seg.explanation?.sections).toEqual({ talk: '', logic: '', relation: '', questions: '' });
    expect(seg.explanation?.content_md).toBe('');
    expect(seg.explanation?.citations).toEqual([]);
    expect(seg.explanation?.error_message).toBe('主备模型均超时');
  });

  it('restores the previous explanation and surfaces a failure notice when a regenerate fails via WS error', async () => {
    seedDoneSegment();
    const previous = useMeetingStore.getState().segments[0].explanation;
    expect(previous?.sections.talk).toContain('滚动十二个月');

    const apiClient = makeApiClient(async () => ({ segment_id: SEGMENT_ID, status: 'streaming' }));
    await useMeetingStore.getState().regenerateSegment(apiClient, SEGMENT_ID);

    // Regenerate in flight: sections start empty and only the new attempt is rendered
    let seg = useMeetingStore.getState().segments[0];
    expect(seg.status).toBe('streaming');
    expect(seg.explanation?.sections.talk).toBe('');
    useMeetingStore.getState().handleExplainDelta({
      segment_id: SEGMENT_ID,
      meeting_id: 'mtg_w17',
      section: 'talk',
      delta: '新一轮复述',
      is_mock: true,
    });
    seg = useMeetingStore.getState().segments[0];
    expect(seg.explanation?.sections.talk).toBe('新一轮复述');

    useMeetingStore.getState().handleWsError({
      code: 'EXPLAIN_TIMEOUT',
      message: '备用模型也超时',
      segment_id: SEGMENT_ID,
    });

    const after = useMeetingStore.getState();
    seg = after.segments[0];
    expect(seg.status).toBe('done');
    expect(seg.explanation?.sections).toEqual(previous?.sections);
    expect(seg.explanation?.error_message).toBe('备用模型也超时');
    expect(after.regeneratingSegmentIds[SEGMENT_ID]).toBeUndefined();
    expect(after.regenerateSnapshots[SEGMENT_ID]).toBeUndefined();
    expect(after.regeneratePendingClear[SEGMENT_ID]).toBeUndefined();

    // A later successful regenerate is authoritative again
    await useMeetingStore.getState().regenerateSegment(apiClient, SEGMENT_ID);
    useMeetingStore.getState().handleExplainDone({
      segment_id: SEGMENT_ID,
      meeting_id: 'mtg_w17',
      verbosity: 'standard',
      sections: { talk: '最终复述', logic: '', relation: '', questions: '1. 追问？' },
      content_md: '### 🗣 他在说什么\n最终复述',
      citations: [],
      model: 'mock-gpt',
      provider: 'mock',
      is_mock: true,
      used_fallback: false,
      latency_ms: 30,
    });
    seg = useMeetingStore.getState().segments[0];
    expect(seg.status).toBe('done');
    expect(seg.explanation?.sections.talk).toBe('最终复述');
    expect(seg.explanation?.error_message).toBeNull();
    expect(useMeetingStore.getState().regenerateSnapshots[SEGMENT_ID]).toBeUndefined();
  });

  it('restores the snapshot when the regenerate HTTP call itself fails', async () => {
    seedDoneSegment();
    const previous = useMeetingStore.getState().segments[0].explanation;
    const apiClient = makeApiClient(async () => {
      throw new Error('409 segment is already streaming');
    });

    await expect(
      useMeetingStore.getState().regenerateSegment(apiClient, SEGMENT_ID),
    ).rejects.toThrow('409');

    const state = useMeetingStore.getState();
    const seg = state.segments[0];
    expect(seg.status).toBe('done');
    expect(seg.explanation?.sections).toEqual(previous?.sections);
    expect(seg.explanation?.error_message).toContain('409');
    expect(state.regeneratingSegmentIds[SEGMENT_ID]).toBeUndefined();
    // The backend may still have accepted the regenerate (lost response / timeout): keep the
    // snapshot and the "next delta clears first" capability (review M2).
    expect(state.regenerateSnapshots[SEGMENT_ID]).toBeDefined();
    expect(state.regeneratePendingClear[SEGMENT_ID]).toBe(true);
    expect(state.renderedAttempts[SEGMENT_ID]).toBeUndefined();
  });

  it('clears before the next delta when the regenerate HTTP call failed but the backend accepted', async () => {
    seedDoneSegment();
    const apiClient = makeApiClient(async () => {
      throw new Error('response lost');
    });
    await expect(
      useMeetingStore.getState().regenerateSegment(apiClient, SEGMENT_ID),
    ).rejects.toThrow('response lost');

    // The late-accepted run starts streaming: it must not append onto the restored explanation
    useMeetingStore.getState().handleExplainDelta({
      segment_id: SEGMENT_ID,
      meeting_id: 'mtg_w17',
      section: 'talk',
      delta: '新一轮复述',
      is_mock: true,
      attempt: 1,
    });
    let seg = useMeetingStore.getState().segments[0];
    expect(seg.explanation?.sections.talk).toBe('新一轮复述');
    expect(seg.explanation?.sections.logic).toBe('');
    expect(seg.explanation?.error_message).toBeNull();

    useMeetingStore.getState().handleExplainDone({
      segment_id: SEGMENT_ID,
      meeting_id: 'mtg_w17',
      verbosity: 'standard',
      sections: { talk: '新一轮终稿', logic: '', relation: '', questions: '' },
      content_md: '### 🗣 他在说什么\n新一轮终稿',
      citations: [],
      model: 'mock-gpt',
      provider: 'mock',
      is_mock: true,
      used_fallback: false,
      latency_ms: 20,
      attempt: 1,
    });

    const state = useMeetingStore.getState();
    seg = state.segments[0];
    expect(seg.explanation?.sections.talk).toBe('新一轮终稿');
    expect(state.regenerateSnapshots[SEGMENT_ID]).toBeUndefined();
    expect(state.regeneratePendingClear[SEGMENT_ID]).toBeUndefined();
  });

  it('restores the snapshot again when the late-accepted run fails', async () => {
    seedDoneSegment();
    const previous = useMeetingStore.getState().segments[0].explanation;
    const apiClient = makeApiClient(async () => {
      throw new Error('response lost');
    });
    await expect(
      useMeetingStore.getState().regenerateSegment(apiClient, SEGMENT_ID),
    ).rejects.toThrow('response lost');

    useMeetingStore.getState().handleExplainDelta({
      segment_id: SEGMENT_ID,
      meeting_id: 'mtg_w17',
      section: 'talk',
      delta: '半截新内容',
      is_mock: true,
      attempt: 1,
    });
    useMeetingStore.getState().handleWsError({
      code: 'EXPLAIN_TIMEOUT',
      message: '新一轮也失败',
      segment_id: SEGMENT_ID,
      attempt: 1,
    });

    const seg = useMeetingStore.getState().segments[0];
    expect(seg.status).toBe('done');
    expect(seg.explanation?.sections).toEqual(previous?.sections);
    expect(seg.explanation?.error_message).toBe('新一轮也失败');
  });

  it('keeps a hydrated completed explanation with a transient notice when an error arrives without a snapshot', () => {
    // Backend H2: a failed regenerate keeps the persisted previous explanation (status done)
    useMeetingStore.setState({
      segments: [makeSegment({ status: 'streaming' })],
      regenerateSnapshots: {},
      renderedAttempts: {},
      regeneratePendingClear: {},
    });

    useMeetingStore.getState().handleWsError({
      code: 'EXPLAIN_TIMEOUT',
      message: '重生成失败',
      segment_id: SEGMENT_ID,
      attempt: 1,
    });

    const seg = useMeetingStore.getState().segments[0];
    expect(seg.status).toBe('done');
    expect(seg.explanation?.sections.talk).toContain('滚动十二个月');
    expect(seg.explanation?.error_message).toBe('重生成失败');
  });

  it('implicitly snapshots a completed explanation cleared by a new run so a later failure restores it', () => {
    useMeetingStore.setState({
      segments: [makeSegment({ status: 'streaming' })],
      regenerateSnapshots: {},
      renderedAttempts: {},
      regeneratePendingClear: {},
    });

    useMeetingStore.getState().handleExplainDelta({
      segment_id: SEGMENT_ID,
      meeting_id: 'mtg_w17',
      section: 'talk',
      delta: '新一轮半截',
      is_mock: true,
      attempt: 1,
    });
    expect(useMeetingStore.getState().segments[0].explanation?.sections.talk).toBe('新一轮半截');

    useMeetingStore.getState().handleWsError({
      code: 'EXPLAIN_TIMEOUT',
      message: '新一轮失败',
      segment_id: SEGMENT_ID,
      attempt: 1,
    });

    const seg = useMeetingStore.getState().segments[0];
    expect(seg.status).toBe('done');
    expect(seg.explanation?.sections.talk).toContain('滚动十二个月');
    expect(seg.explanation?.error_message).toBe('新一轮失败');
  });

  it('never concatenates old and new text when the first delta of a regenerate arrives after a re-hydration', async () => {
    seedDoneSegment();
    const apiClient = makeApiClient(async () => ({ segment_id: SEGMENT_ID, status: 'streaming' }));
    await useMeetingStore.getState().regenerateSegment(apiClient, SEGMENT_ID);

    // Simulate a hydrate / loadSegments race that restores the server-side explanation
    useMeetingStore.setState({ segments: [makeSegment({ status: 'streaming' })] });

    useMeetingStore.getState().handleExplainDelta({
      segment_id: SEGMENT_ID,
      meeting_id: 'mtg_w17',
      section: 'talk',
      delta: '新一轮复述',
      is_mock: true,
    });

    const seg = useMeetingStore.getState().segments[0];
    expect(seg.explanation?.sections.talk).toBe('新一轮复述');
    expect(seg.explanation?.sections.logic).toBe('');
    expect(useMeetingStore.getState().regeneratePendingClear[SEGMENT_ID]).toBeUndefined();
  });

  it('keeps the earliest snapshot on rapid re-clicks so the last usable explanation survives', async () => {
    seedDoneSegment();
    const previous = useMeetingStore.getState().segments[0].explanation;
    const apiClient = makeApiClient(async () => ({ segment_id: SEGMENT_ID, status: 'streaming' }));

    await useMeetingStore.getState().regenerateSegment(apiClient, SEGMENT_ID);
    useMeetingStore.getState().handleExplainDelta({
      segment_id: SEGMENT_ID,
      meeting_id: 'mtg_w17',
      section: 'talk',
      delta: '第一次重生成',
      is_mock: true,
    });
    await useMeetingStore.getState().regenerateSegment(apiClient, SEGMENT_ID);

    useMeetingStore.getState().handleWsError({
      code: 'EXPLAIN_TIMEOUT',
      message: '两次重生成都失败',
      segment_id: SEGMENT_ID,
    });

    const seg = useMeetingStore.getState().segments[0];
    expect(seg.status).toBe('done');
    expect(seg.explanation?.sections).toEqual(previous?.sections);
    expect(seg.explanation?.error_message).toBe('两次重生成都失败');
  });
});

describe('M17-FE-001 streaming explain failure state (ExplainCardStream)', () => {
  const baseProps = {
    utterances: [],
    verbosity: 'standard' as const,
    explainingNow: false,
    regeneratingSegmentIds: {},
    feedbackSubmittingIds: {},
    canTriggerExplain: true,
    onChangeVerbosity: vi.fn(),
    onExplainNow: vi.fn(),
    onRegenerate: vi.fn(),
    onFeedback: vi.fn(),
    onAskSegment: vi.fn(),
    onClickCitation: vi.fn(),
  };

  beforeEach(() => {
    baseProps.onRegenerate.mockClear();
  });

  it('renders a failed card with the error message and a regenerate entry, never the half-streamed text', () => {
    const failed = makeSegment({
      status: 'failed',
      explanation: makeExplanation({
        sections: { talk: '半截正文不应展示', logic: '', relation: '', questions: '' },
        content_md: '',
        error_message: '主备模型均超时',
      }),
    });

    render(
      <TooltipProvider>
        <ExplainCardStream {...baseProps} segments={[failed]} />
      </TooltipProvider>,
    );

    const card = screen.getByTestId(`segment-card-${SEGMENT_ID}`);
    expect(card).toHaveAttribute('data-failed', 'true');

    const alert = screen.getByTestId(`segment-failed-${SEGMENT_ID}`);
    expect(alert).toHaveAttribute('role', 'alert');
    expect(alert).toHaveTextContent('主备模型均超时');
    expect(screen.queryByText('半截正文不应展示')).not.toBeInTheDocument();
    expect(screen.queryByTestId(`segment-section-talk-${SEGMENT_ID}`)).not.toBeInTheDocument();

    fireEvent.click(screen.getByTestId(`failed-regenerate-${SEGMENT_ID}`));
    expect(baseProps.onRegenerate).toHaveBeenCalledWith(SEGMENT_ID);
  });

  it('renders the regenerate failure notice on a restored card while keeping the previous explanation', () => {
    const restored = makeSegment({
      status: 'done',
      explanation: makeExplanation({ error_message: '备用模型也超时' }),
    });

    render(
      <TooltipProvider>
        <ExplainCardStream {...baseProps} segments={[restored]} />
      </TooltipProvider>,
    );

    const notice = screen.getByTestId(`regenerate-failed-${SEGMENT_ID}`);
    expect(notice).toHaveAttribute('role', 'alert');
    expect(notice).toHaveTextContent('重新生成失败');
    expect(notice).toHaveTextContent('备用模型也超时');

    // Previous explanation is still readable
    expect(screen.getByTestId(`segment-section-talk-${SEGMENT_ID}`)).toHaveTextContent(
      '积分有效期从自然年清零改为滚动十二个月。',
    );

    fireEvent.click(screen.getByTestId(`regenerate-retry-${SEGMENT_ID}`));
    expect(baseProps.onRegenerate).toHaveBeenCalledWith(SEGMENT_ID);
  });

  it('does not render a failure notice on a healthy card', () => {
    render(
      <TooltipProvider>
        <ExplainCardStream {...baseProps} segments={[makeSegment()]} />
      </TooltipProvider>,
    );
    expect(screen.queryByTestId(`regenerate-failed-${SEGMENT_ID}`)).not.toBeInTheDocument();
    expect(screen.queryByTestId(`segment-failed-${SEGMENT_ID}`)).not.toBeInTheDocument();
  });
});
