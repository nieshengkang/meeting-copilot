// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import { normalizeAttempt, useMeetingStore } from '../src/stores/meetingStore';
import type { ExplainSectionKey, ExplanationSections } from '../src/types/contract';

const SEGMENT_ID = 'seg_w17_attempt';
const MEETING_ID = 'mtg_w17';

function createSegment(): void {
  useMeetingStore.getState().handleSegmentCreated({
    segment_id: SEGMENT_ID,
    meeting_id: MEETING_ID,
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
}

function delta(section: ExplainSectionKey, text: string, attempt?: number): void {
  useMeetingStore.getState().handleExplainDelta({
    segment_id: SEGMENT_ID,
    meeting_id: MEETING_ID,
    section,
    ...(section === 'relation' ? { citation_policy: 'checked_v1' } : {}),
    delta: text,
    is_mock: true,
    ...(attempt === undefined ? {} : { attempt }),
  });
}

function sections(): ExplanationSections | undefined {
  return useMeetingStore.getState().segments[0].explanation?.sections;
}

function makeApiClient(): LocalCoreApiClient {
  return {
    regenerateSegment: vi.fn(async () => ({ segment_id: SEGMENT_ID, status: 'streaming' })),
  } as unknown as LocalCoreApiClient;
}

describe('M17-FE-002 attempt-based reset (meetingStore)', () => {
  beforeEach(() => {
    localStorage.clear();
    useMeetingStore.getState().reset();
  });

  it('normalizes attempt values (absent / invalid -> 1)', () => {
    expect(normalizeAttempt(undefined)).toBe(1);
    expect(normalizeAttempt(null)).toBe(1);
    expect(normalizeAttempt(0)).toBe(1);
    expect(normalizeAttempt(-1)).toBe(1);
    expect(normalizeAttempt(Number.NaN)).toBe(1);
    expect(normalizeAttempt('2')).toBe(1);
    expect(normalizeAttempt(1)).toBe(1);
    expect(normalizeAttempt(2)).toBe(2);
    expect(normalizeAttempt(2.7)).toBe(2);
  });

  it('resets sections when the attempt increases (primary -> fallback) so text is never duplicated', () => {
    createSegment();
    delta('talk', '主模型复述', 1);
    delta('logic', '- 主模型逻辑', 1);
    delta('talk', '备用模型复述', 2);
    delta('logic', '- 备用模型逻辑', 2);

    expect(sections()).toEqual({
      talk: '备用模型复述',
      logic: '- 备用模型逻辑',
      relation: '',
      questions: '',
    });
    expect(useMeetingStore.getState().renderedAttempts[SEGMENT_ID]).toBe(2);
  });

  it('appends deltas within the same attempt in order', () => {
    createSegment();
    delta('talk', 'A', 1);
    delta('talk', 'B', 1);
    delta('questions', 'Q', 1);

    expect(sections()).toEqual({ talk: 'AB', logic: '', relation: '', questions: 'Q' });
    expect(useMeetingStore.getState().renderedAttempts[SEGMENT_ID]).toBe(1);
  });

  it('treats a missing attempt as attempt 1 (backward compatible with the old backend)', () => {
    createSegment();
    delta('talk', '旧后端A');
    delta('talk', '旧后端B');

    expect(sections()?.talk).toBe('旧后端A旧后端B');
    expect(useMeetingStore.getState().renderedAttempts[SEGMENT_ID]).toBe(1);

    delta('talk', '新尝试', 2);
    expect(sections()?.talk).toBe('新尝试');
  });

  it('ignores a stale delta from an older attempt (attempt < recorded), like stale errors', () => {
    createSegment();
    delta('talk', '第二次尝试', 2);
    delta('talk', '陈旧增量', 1);

    expect(sections()?.talk).toBe('第二次尝试');
    expect(useMeetingStore.getState().renderedAttempts[SEGMENT_ID]).toBe(2);
  });

  it('clears and renders when nothing was recorded yet, even if a completed explanation is on screen', () => {
    // Hydrated while the backend was regenerating: server-side previous explanation, no local record
    useMeetingStore.setState({
      segments: [
        {
          segment_id: SEGMENT_ID,
          meeting_id: MEETING_ID,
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
          explanation: {
            segment_id: SEGMENT_ID,
            verbosity: 'standard',
            sections: { talk: '上一版复述', logic: '- 上一版逻辑', relation: '', questions: '' },
            content_md: '### 🗣 他在说什么\n上一版复述',
            citations: [],
            model: 'mock-gpt',
            provider: 'mock',
            is_mock: true,
            used_fallback: false,
            latency_ms: 20,
            feedback: 0,
            error_message: null,
          },
        },
      ],
      renderedAttempts: {},
      regenerateSnapshots: {},
      regeneratePendingClear: {},
    });

    delta('talk', '新一轮复述', 1);

    expect(sections()).toEqual({ talk: '新一轮复述', logic: '', relation: '', questions: '' });
    expect(useMeetingStore.getState().renderedAttempts[SEGMENT_ID]).toBe(1);
    // The completed explanation that was on screen is kept as an implicit snapshot (backend H2)
    expect(useMeetingStore.getState().regenerateSnapshots[SEGMENT_ID]?.status).toBe('done');
  });

  it('does not use a section-order heuristic: out-of-order sections in one attempt are kept', () => {
    createSegment();
    delta('questions', '先出问题', 1);
    delta('relation', '再出关系', 1);

    expect(sections()).toEqual({
      talk: '',
      logic: '',
      relation: '再出关系',
      questions: '先出问题',
    });
  });

  it('ignores a stale error from an older attempt and handles the current one', () => {
    createSegment();
    delta('talk', '备用模型复述', 2);

    useMeetingStore.getState().handleWsError({
      code: 'EXPLAIN_TIMEOUT',
      message: '主模型超时',
      segment_id: SEGMENT_ID,
      attempt: 1,
    });

    let seg = useMeetingStore.getState().segments[0];
    expect(seg.status).toBe('streaming');
    expect(seg.explanation?.sections.talk).toBe('备用模型复述');
    expect(useMeetingStore.getState().lastError).toBe('[EXPLAIN_TIMEOUT] 主模型超时');

    useMeetingStore.getState().handleWsError({
      code: 'EXPLAIN_TIMEOUT',
      message: '备用模型也超时',
      segment_id: SEGMENT_ID,
      attempt: 2,
    });

    seg = useMeetingStore.getState().segments[0];
    expect(seg.status).toBe('failed');
    expect(seg.explanation?.sections.talk).toBe('');
    expect(seg.explanation?.error_message).toBe('备用模型也超时');
  });

  it('treats an error without attempt as the current attempt even after a newer attempt rendered', () => {
    createSegment();
    delta('talk', '备用模型复述', 2);

    useMeetingStore.getState().handleWsError({
      code: 'EXPLAIN_TIMEOUT',
      message: '旧后端错误',
      segment_id: SEGMENT_ID,
    });

    const seg = useMeetingStore.getState().segments[0];
    expect(seg.status).toBe('failed');
    expect(seg.explanation?.sections.talk).toBe('');
  });

  it('records the attempt on explain.done and clears the regenerate snapshot', async () => {
    createSegment();
    delta('talk', '首轮', 1);
    useMeetingStore.getState().handleExplainDone({
      segment_id: SEGMENT_ID,
      meeting_id: MEETING_ID,
      verbosity: 'standard',
      sections: { talk: '首轮终稿', logic: '', relation: '', questions: '' },
      content_md: '',
      citations: [],
      model: 'mock-gpt',
      provider: 'mock',
      is_mock: true,
      used_fallback: false,
      latency_ms: 10,
      attempt: 1,
    });
    expect(useMeetingStore.getState().renderedAttempts[SEGMENT_ID]).toBe(1);

    await useMeetingStore.getState().regenerateSegment(makeApiClient(), SEGMENT_ID);
    expect(useMeetingStore.getState().regenerateSnapshots[SEGMENT_ID]).toBeDefined();
    expect(useMeetingStore.getState().renderedAttempts[SEGMENT_ID]).toBeUndefined();

    delta('talk', '重生成中', 1);
    useMeetingStore.getState().handleExplainDone({
      segment_id: SEGMENT_ID,
      meeting_id: MEETING_ID,
      verbosity: 'standard',
      sections: { talk: '重生成终稿', logic: '', relation: '', questions: '' },
      content_md: '',
      citations: [],
      model: 'mock-gpt',
      provider: 'mock',
      is_mock: true,
      used_fallback: true,
      latency_ms: 12,
      attempt: 2,
    });

    const state = useMeetingStore.getState();
    expect(state.segments[0].explanation?.sections.talk).toBe('重生成终稿');
    expect(state.regenerateSnapshots[SEGMENT_ID]).toBeUndefined();
    expect(state.regeneratePendingClear[SEGMENT_ID]).toBeUndefined();
    expect(state.renderedAttempts[SEGMENT_ID]).toBe(2);
  });

  it('drops a restored explanation and its failure notice when a new attempt starts', async () => {
    createSegment();
    delta('talk', '首轮', 1);
    useMeetingStore.getState().handleExplainDone({
      segment_id: SEGMENT_ID,
      meeting_id: MEETING_ID,
      verbosity: 'standard',
      sections: { talk: '首轮终稿', logic: '', relation: '', questions: '' },
      content_md: '',
      citations: [],
      model: 'mock-gpt',
      provider: 'mock',
      is_mock: true,
      used_fallback: false,
      latency_ms: 10,
    });

    const apiClient = makeApiClient();
    await useMeetingStore.getState().regenerateSegment(apiClient, SEGMENT_ID);
    useMeetingStore.getState().handleWsError({
      code: 'EXPLAIN_TIMEOUT',
      message: '重生成失败',
      segment_id: SEGMENT_ID,
      attempt: 1,
    });
    expect(useMeetingStore.getState().segments[0].explanation?.error_message).toBe('重生成失败');

    await useMeetingStore.getState().regenerateSegment(apiClient, SEGMENT_ID);
    delta('talk', '再次重生成', 1);

    const exp = useMeetingStore.getState().segments[0].explanation;
    expect(exp?.sections.talk).toBe('再次重生成');
    expect(exp?.error_message).toBeNull();
  });
});
