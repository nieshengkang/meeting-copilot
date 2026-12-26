import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import {
  buildExplanationMarkdown,
  useMeetingStore,
} from '../src/stores/meetingStore';

describe('meetingStore (M4 segments, streaming explain/ask, feedback, regenerate & hydratedMeetingId guard)', () => {
  beforeEach(() => {
    localStorage.clear();
    useMeetingStore.getState().reset();
  });

  it('assembles segment.created -> explain.delta across 4 sections -> explain.done with citations, is_merged and used_fallback', () => {
    const store = useMeetingStore.getState();

    store.handleSegmentCreated({
      segment_id: 'seg_10',
      meeting_id: 'mtg_1',
      seq_num: 1,
      speaker_id: 'spk_other',
      speaker_name: '他人',
      speaker_color: '#2563eb',
      start_ms: 1000,
      end_ms: 4000,
      raw_text: '这次积分过期改成滚动12个月，和V2的自然年清零不一样。',
      utterance_ids: ['utt_1', 'utt_2'],
      is_merged: true,
      status: 'streaming',
    });

    expect(useMeetingStore.getState().segments).toHaveLength(1);
    expect(useMeetingStore.getState().segments[0].is_merged).toBe(true);

    // Stream talk section in two chunks
    store.handleExplainDelta({
      segment_id: 'seg_10',
      meeting_id: 'mtg_1',
      section: 'talk',
      delta: '积分有效期从每年底统一清零，',
      is_mock: true,
    });
    store.handleExplainDelta({
      segment_id: 'seg_10',
      meeting_id: 'mtg_1',
      section: 'talk',
      delta: '改成满12个月过期。',
      is_mock: true,
    });
    store.handleExplainDelta({
      segment_id: 'seg_10',
      meeting_id: 'mtg_1',
      section: 'logic',
      delta: '- 每笔积分独立记录过期时间',
      is_mock: true,
    });
    store.handleExplainDelta({
      segment_id: 'seg_10',
      meeting_id: 'mtg_1',
      section: 'relation',
      citation_policy: 'checked_v1',
      delta: '对比历史 PRD 为规则修改 [#1]。',
      is_mock: true,
    });
    store.handleExplainDelta({
      segment_id: 'seg_10',
      meeting_id: 'mtg_1',
      section: 'questions',
      delta: '1. 存量老积分如何迁移？',
      is_mock: true,
    });

    const streamingSeg = useMeetingStore.getState().segments[0];
    expect(streamingSeg.status).toBe('streaming');
    expect(streamingSeg.explanation?.sections).toEqual({
      talk: '积分有效期从每年底统一清零，改成满12个月过期。',
      logic: '- 每笔积分独立记录过期时间',
      relation: '对比历史 PRD 为规则修改 [#1]。',
      questions: '1. 存量老积分如何迁移？',
    });

    // Finalize with explain.done
    store.handleExplainDone({
      segment_id: 'seg_10',
      meeting_id: 'mtg_1',
      verbosity: 'standard',
      sections: {
        talk: '积分有效期从每年底统一清零，改成满12个月过期。',
        logic: '- 每笔积分独立记录过期时间',
        relation: '对比历史 PRD 为规则修改 [#1]。',
        questions: '1. 存量老积分如何迁移？',
      },
      content_md: '### 🗣 他在说什么\n...',
      citations: [
        {
          citation_index: 1,
          chunk_id: 'chk_100',
          doc_id: 'doc_points',
          kb_id: 'default',
          doc_name: '积分体系PRD-V2.docx',
          version: 'V2',
          heading_path: '3.2 过期策略',
          snippet: 'V2规定积分按自然年清零',
          score: 0.0325,
        },
      ],
      model: 'mock-gpt',
      provider: 'mock',
      is_mock: true,
      used_fallback: true,
      latency_ms: 52,
    });

    const finalSeg = useMeetingStore.getState().segments[0];
    expect(finalSeg.status).toBe('done');
    expect(finalSeg.explanation?.used_fallback).toBe(true);
    expect(finalSeg.explanation?.citations).toHaveLength(1);
    expect(finalSeg.explanation?.citations[0].chunk_id).toBe('chk_100');

    // Markdown export respects standard vs concise verbosity
    const stdMd = buildExplanationMarkdown(finalSeg, 'standard');
    expect(stdMd).toContain('### 🧩 业务逻辑');
    expect(stdMd).toContain('### 📚 和以往需求的关系');

    const conciseMd = buildExplanationMarkdown(finalSeg, 'concise');
    expect(conciseMd).toContain('### 🗣 他在说什么');
    expect(conciseMd).toContain('### ❓ 你可以问');
    expect(conciseMd).not.toContain('### 🧩 业务逻辑');
  });

  it('guards history hydration with hydratedMeetingId so WS status arriving first still pulls utterances, segments and qas', async () => {
    const store = useMeetingStore.getState();

    // WS first frame arrives before hydrateCurrentMeeting runs
    store.handleStatusEvent({
      state: 'listening',
      backend_ready: true,
      ws_connected: true,
      meeting_id: 'mtg_ws_first',
      meeting_title: 'WS先到评审会',
      audio_levels: { loopback: 0.2, mic: 0.1 },
      error: null,
    });

    expect(useMeetingStore.getState().meetingId).toBe('mtg_ws_first');
    expect(useMeetingStore.getState().hydratedMeetingId).toBeNull();

    const getUtterancesSpy = vi.fn(async () => [
      {
        utterance_id: 'utt_persisted_1',
        meeting_id: 'mtg_ws_first',
        speaker_id: 'spk_other',
        speaker_name: '他人',
        speaker_color: '#2563eb',
        channel: 'loopback' as const,
        text: '持久化转写句',
        start_ms: 500,
        end_ms: 1500,
      },
    ]);
    const getSegmentsSpy = vi.fn(async () => [
      {
        segment_id: 'seg_persisted_1',
        meeting_id: 'mtg_ws_first',
        seq_num: 1,
        speaker_id: 'spk_other',
        speaker_name: '他人',
        speaker_color: '#2563eb',
        start_ms: 500,
        end_ms: 1500,
        raw_text: '持久化转写句',
        utterance_ids: ['utt_persisted_1'],
        is_merged: false,
        status: 'done' as const,
        explanation: null,
      },
    ]);
    const getQasSpy = vi.fn(async () => [
      {
        ask_id: 'ask_persisted_1',
        meeting_id: 'mtg_ws_first',
        question: '历史问题',
        answer_md: '历史回答',
        citations: [],
        is_mock: true,
        status: 'done' as const,
      },
    ]);

    const apiClient = {
      getCurrentMeeting: vi.fn(async () => ({
        meeting: {
          id: 'mtg_ws_first',
          title: 'WS先到评审会',
          kb_ids: ['default', 'kb_points'],
          status: 'active',
          source_mode: 'mock',
          is_mock: true,
        },
      })),
      getMeetingUtterances: getUtterancesSpy,
      getMeetingSegments: getSegmentsSpy,
      getMeetingQas: getQasSpy,
    } as unknown as LocalCoreApiClient;

    await useMeetingStore
      .getState()
      .hydrateCurrentMeeting(apiClient, 'mtg_ws_first');

    expect(getUtterancesSpy).toHaveBeenCalledWith('mtg_ws_first');
    expect(getSegmentsSpy).toHaveBeenCalledWith('mtg_ws_first');
    expect(getQasSpy).toHaveBeenCalledWith('mtg_ws_first');
    expect(useMeetingStore.getState().hydratedMeetingId).toBe('mtg_ws_first');
    expect(useMeetingStore.getState().utterances).toHaveLength(1);
    expect(useMeetingStore.getState().segments).toHaveLength(1);
    expect(useMeetingStore.getState().qas).toHaveLength(1);
    expect(useMeetingStore.getState().selectedKbIds).toEqual([
      'default',
      'kb_points',
    ]);
  });

  it('handles feedback, regenerate, explainNow, askQuestion + ask.delta/done and openCitationPreview', async () => {
    useMeetingStore.setState({
      meetingId: 'mtg_active',
      segments: [
        {
          segment_id: 'seg_1',
          meeting_id: 'mtg_active',
          seq_num: 1,
          speaker_id: 'spk_other',
          speaker_name: '他人',
          speaker_color: '#2563eb',
          start_ms: 0,
          end_ms: 2000,
          raw_text: '积分改为滚动12个月。',
          utterance_ids: ['utt_1'],
          is_merged: false,
          status: 'done',
          explanation: {
            segment_id: 'seg_1',
            verbosity: 'standard',
            sections: {
              talk: '原人话解释',
              logic: '原逻辑',
              relation: '原对比',
              questions: '原追问',
            },
            content_md: '',
            citations: [],
            model: 'mock-gpt',
            provider: 'mock',
            is_mock: true,
            used_fallback: false,
            latency_ms: 30,
            feedback: 0,
          },
        },
      ],
    });

    const explainNowSpy = vi.fn(async () => ({
      segment_id: 'seg_2',
      meeting_id: 'mtg_active',
      is_merged: false,
      status: 'pending' as const,
    }));
    const regenerateSpy = vi.fn(async () => ({
      segment_id: 'seg_1',
      status: 'streaming' as const,
    }));
    const feedbackSpy = vi.fn(async (_id: string, fb: -1 | 0 | 1) => ({
      segment_id: 'seg_1',
      feedback: fb,
    }));
    const askSpy = vi.fn(async () => ({
      ask_id: 'ask_99',
      meeting_id: 'mtg_active',
      segment_id: 'seg_1',
      selected_text: '滚动12个月',
      question: '举个例子',
      status: 'streaming' as const,
      is_mock: true,
    }));
    const getDocumentDetailSpy = vi.fn(async () => ({
      document: {
        id: 'doc_1',
        kb_id: 'default',
        filename: '积分体系PRD.md',
        version: 'V2',
        file_ext: '.md',
        file_size: 256,
        status: 'ready' as const,
        error_message: '',
        chunk_count: 1,
        enabled: true,
        created_at: '',
        updated_at: '',
      },
      content_md: '# 积分体系PRD',
      chunks: [
        {
          id: 'chk_target',
          chunk_index: 0,
          heading_path: '3.2 过期策略',
          content: '积分按自然年清零',
          char_count: 8,
        },
      ],
    }));

    const apiClient = {
      explainNow: explainNowSpy,
      regenerateSegment: regenerateSpy,
      submitSegmentFeedback: feedbackSpy,
      askMeetingQuestion: askSpy,
      getDocumentDetail: getDocumentDetailSpy,
    } as unknown as LocalCoreApiClient;

    // 1. Feedback 👍
    await useMeetingStore
      .getState()
      .submitSegmentFeedback(apiClient, 'seg_1', 1);
    expect(feedbackSpy).toHaveBeenCalledWith('seg_1', 1);
    expect(useMeetingStore.getState().segments[0].explanation?.feedback).toBe(1);

    // 2. Regenerate
    await useMeetingStore
      .getState()
      .regenerateSegment(apiClient, 'seg_1', 'concise');
    expect(regenerateSpy).toHaveBeenCalledWith('seg_1', { verbosity: 'concise' });
    expect(useMeetingStore.getState().segments[0].status).toBe('streaming');

    // 3. Explain Now
    await useMeetingStore.getState().triggerExplainNow(apiClient);
    expect(explainNowSpy).toHaveBeenCalledWith('mtg_active', undefined);

    // 4. Ask Question + ask.delta -> ask.done
    useMeetingStore.getState().setAskContext({
      segmentId: 'seg_1',
      selectedText: '滚动12个月',
    });
    await useMeetingStore.getState().askQuestion(apiClient, '举个例子');
    expect(askSpy).toHaveBeenCalledWith('mtg_active', {
      question: '举个例子',
      selected_text: '滚动12个月',
      segment_id: 'seg_1',
    });

    useMeetingStore.getState().handleAskDelta({
      ask_id: 'ask_99',
      meeting_id: 'mtg_active',
      citation_policy: 'checked_v1',
      delta: '例如用户在2026年3月获得100积分，',
      is_mock: true,
    });
    useMeetingStore.getState().handleAskDelta({
      ask_id: 'ask_99',
      meeting_id: 'mtg_active',
      citation_policy: 'checked_v1',
      delta: '将在2027年3月过期。',
      is_mock: true,
    });
    expect(useMeetingStore.getState().qas[0].answer_md).toBe(
      '例如用户在2026年3月获得100积分，将在2027年3月过期。',
    );

    useMeetingStore.getState().handleAskDone({
      ask_id: 'ask_99',
      meeting_id: 'mtg_active',
      question: '举个例子',
      selected_text: '滚动12个月',
      segment_id: 'seg_1',
      answer_md: '例如用户在2026年3月获得100积分，将在2027年3月过期。',
      citations: [
        {
          citation_index: 1,
          chunk_id: 'chk_target',
          doc_id: 'doc_1',
          kb_id: 'default',
          doc_name: '积分体系PRD.md',
          version: 'V2',
          heading_path: '3.2 过期策略',
          snippet: '积分按自然年清零',
          score: 0.032,
        },
      ],
      model: 'mock-gpt',
      provider: 'mock',
      is_mock: true,
    });
    expect(useMeetingStore.getState().qas[0].status).toBe('done');
    expect(useMeetingStore.getState().qas[0].citations).toHaveLength(1);

    // 5. Open Citation Preview switches rightDrawerTab to 'preview' & highlights chunk
    await useMeetingStore
      .getState()
      .openCitationPreview(apiClient, useMeetingStore.getState().qas[0].citations[0]);
    expect(getDocumentDetailSpy).toHaveBeenCalledWith('doc_1');
    expect(useMeetingStore.getState().rightDrawerTab).toBe('preview');
    expect(useMeetingStore.getState().rightPreview.highlightChunkId).toBe(
      'chk_target',
    );
  });
});
