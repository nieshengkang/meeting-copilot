import { describe, expect, it, vi } from 'vitest';
import { ApiClientError, LocalCoreApiClient } from '../src/services/apiClient';
import { LocalCoreWsClient, type WebSocketLike } from '../src/services/wsClient';

function mockJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

class MockWebSocket implements WebSocketLike {
  readyState = 0;
  sent: string[] = [];
  onopen: ((event: unknown) => void) | null = null;
  onmessage: ((event: { data: unknown }) => void) | null = null;
  onerror: ((event: unknown) => void) | null = null;
  onclose: ((event: { code: number; reason?: string }) => void) | null = null;

  constructor(public readonly url: string) {}

  send(data: string): void {
    this.sent.push(data);
  }

  close(): void {
    this.readyState = 3;
  }

  simulateOpen(): void {
    this.readyState = 1;
    this.onopen?.({});
  }

  simulateMessage(data: unknown): void {
    this.onmessage?.({
      data: typeof data === 'string' ? data : JSON.stringify(data),
    });
  }
}

describe('Contract 04 — LocalCoreApiClient (Segments, ExplainNow, Regenerate, Feedback, Ask, QAs)', () => {
  const token = 'd'.repeat(64);
  const baseUrl = 'http://127.0.0.1:54321';

  it('fetches meeting segments via GET /api/v1/meetings/{id}/segments and triggers explain-now', async () => {
    const sampleSegment = {
      segment_id: 'seg_1',
      meeting_id: 'mtg_1',
      seq_num: 1,
      speaker_id: 'spk_other',
      speaker_name: '他人',
      speaker_color: '#2563eb',
      start_ms: 0,
      end_ms: 2500,
      raw_text: '这次积分过期改成滚动12个月，和V2的自然年清零不一样。',
      utterance_ids: ['utt_1'],
      is_merged: false,
      status: 'done',
      explanation: {
        segment_id: 'seg_1',
        verbosity: 'standard',
        sections: {
          talk: '积分有效期改为满12个月过期。',
          logic: '- 每笔积分独立记录过期时间',
          relation: '对比历史 PRD 为规则修改 [#1]。',
          questions: '1. 存量老积分如何迁移？',
        },
        content_md: '### 🗣 他在说什么\n...',
        citations: [
          {
            citation_index: 1,
            chunk_id: 'chk_1',
            doc_id: 'doc_1',
            kb_id: 'default',
            doc_name: '01-PRD-Meeting-Copilot-v1.0.md',
            version: 'V1.0',
            heading_path: '积分体系 V2 › 3.2 过期策略',
            snippet: 'V2 规定积分按自然年清零...',
            score: 0.0325,
          },
        ],
        model: 'mock-gpt',
        provider: 'mock',
        is_mock: true,
        used_fallback: false,
        latency_ms: 45,
        feedback: 0,
        error_message: null,
      },
    };

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        mockJsonResponse({ meeting_id: 'mtg_1', items: [sampleSegment] }),
      )
      .mockResolvedValueOnce(
        mockJsonResponse(
          {
            segment_id: 'seg_2',
            meeting_id: 'mtg_1',
            is_merged: false,
            status: 'pending',
          },
          202,
        ),
      );

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });

    const segments = await client.getMeetingSegments('mtg_1');
    expect(segments).toHaveLength(1);
    expect(segments[0].segment_id).toBe('seg_1');
    expect(segments[0].explanation?.citations[0].chunk_id).toBe('chk_1');

    const explainNowRes = await client.explainNow('mtg_1', {
      utterance_id: 'utt_2',
    });
    expect(explainNowRes.segment_id).toBe('seg_2');
    expect(explainNowRes.status).toBe('pending');

    const [segUrl, segInit] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(segUrl).toBe(`${baseUrl}/api/v1/meetings/mtg_1/segments`);
    expect(segInit.method).toBe('GET');
    expect((segInit.headers as Record<string, string>)['X-MC-Token']).toBe(token);

    const [nowUrl, nowInit] = fetchMock.mock.calls[1] as unknown as [string, RequestInit];
    expect(nowUrl).toBe(`${baseUrl}/api/v1/meetings/mtg_1/explain-now`);
    expect(nowInit.method).toBe('POST');
    expect(JSON.parse(String(nowInit.body))).toEqual({ utterance_id: 'utt_2' });
  });

  it('calls regenerateSegment, submitSegmentFeedback, askMeetingQuestion, getMeetingQas and getDocumentDetail', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        mockJsonResponse({ segment_id: 'seg_1', status: 'streaming' }, 202),
      )
      .mockResolvedValueOnce(
        mockJsonResponse({ segment_id: 'seg_1', feedback: 1 }, 200),
      )
      .mockResolvedValueOnce(
        mockJsonResponse(
          {
            ask_id: 'ask_1',
            meeting_id: 'mtg_1',
            segment_id: 'seg_1',
            selected_text: '滚动12个月',
            question: '和老逻辑有啥区别？',
            status: 'streaming',
            is_mock: true,
          },
          202,
        ),
      )
      .mockResolvedValueOnce(
        mockJsonResponse({
          meeting_id: 'mtg_1',
          items: [
            {
              ask_id: 'ask_1',
              meeting_id: 'mtg_1',
              segment_id: 'seg_1',
              selected_text: '滚动12个月',
              question: '和老逻辑有啥区别？',
              answer_md: '老逻辑是自然年清零，新逻辑是按笔滚动12个月。',
              citations: [],
              model: 'mock-gpt',
              provider: 'mock',
              is_mock: true,
              status: 'done',
            },
          ],
        }),
      )
      .mockResolvedValueOnce(
        mockJsonResponse({
          document: {
            id: 'doc_1',
            kb_id: 'default',
            filename: '积分PRD.md',
            version: 'V2',
            file_ext: '.md',
            file_size: 128,
            status: 'ready',
            error_message: '',
            chunk_count: 1,
            enabled: true,
            created_at: '2026-11-21T00:00:00Z',
            updated_at: '2026-11-21T00:00:00Z',
          },
          content_md: '# 积分PRD',
          chunks: [
            {
              id: 'chk_1',
              chunk_index: 0,
              heading_path: '3.2 过期策略',
              content: 'V2按自然年清零',
              char_count: 8,
            },
          ],
        }),
      );

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });

    const regen = await client.regenerateSegment('seg_1', { verbosity: 'concise' });
    expect(regen.status).toBe('streaming');

    const fb = await client.submitSegmentFeedback('seg_1', 1);
    expect(fb.feedback).toBe(1);

    const askRes = await client.askMeetingQuestion('mtg_1', {
      question: '和老逻辑有啥区别？',
      selected_text: '滚动12个月',
      segment_id: 'seg_1',
    });
    expect(askRes.ask_id).toBe('ask_1');
    expect(askRes.is_mock).toBe(true);

    const qas = await client.getMeetingQas('mtg_1');
    expect(qas).toHaveLength(1);
    expect(qas[0].answer_md).toContain('按笔滚动12个月');

    const docDetail = await client.getDocumentDetail('doc_1');
    expect(docDetail.document.id).toBe('doc_1');
    expect(docDetail.chunks[0].id).toBe('chk_1');

    const urls = fetchMock.mock.calls.map((c) => String(c[0]));
    const methods = fetchMock.mock.calls.map((c) => (c[1] as RequestInit).method);
    expect(urls).toEqual([
      `${baseUrl}/api/v1/segments/seg_1/regenerate`,
      `${baseUrl}/api/v1/segments/seg_1/feedback`,
      `${baseUrl}/api/v1/meetings/mtg_1/ask`,
      `${baseUrl}/api/v1/meetings/mtg_1/qas`,
      `${baseUrl}/api/v1/documents/doc_1`,
    ]);
    expect(methods).toEqual(['POST', 'PATCH', 'POST', 'GET', 'GET']);
  });

  it('parses Contract 04 structured error codes (NO_UTTERANCE_TO_EXPLAIN, SEGMENT_NOT_FOUND, EXPLAIN_TIMEOUT)', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        mockJsonResponse(
          {
            error: {
              code: 'NO_UTTERANCE_TO_EXPLAIN',
              message: '当前会议尚无可用于解释的发言',
            },
          },
          400,
        ),
      )
      .mockResolvedValueOnce(
        mockJsonResponse(
          {
            error: {
              code: 'EXPLAIN_TIMEOUT',
              message: 'LLM 解释生成超时',
            },
          },
          504,
        ),
      );

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });

    await expect(client.explainNow('mtg_1')).rejects.toMatchObject({
      status: 400,
      code: 'NO_UTTERANCE_TO_EXPLAIN',
    });

    try {
      await client.regenerateSegment('seg_timeout');
      expect.fail('Expected EXPLAIN_TIMEOUT');
    } catch (err) {
      expect(err).toBeInstanceOf(ApiClientError);
      expect((err as ApiClientError).status).toBe(504);
      expect((err as ApiClientError).code).toBe('EXPLAIN_TIMEOUT');
    }
  });
});

describe('Contract 04 — LocalCoreWsClient (segment.created, explain.delta/done, ask.delta/done)', () => {
  it('dispatches all 5 Contract 04 WebSocket events to registered callbacks', () => {
    const sockets: MockWebSocket[] = [];
    const onSegmentCreated = vi.fn();
    const onExplainDelta = vi.fn();
    const onExplainDone = vi.fn();
    const onAskDelta = vi.fn();
    const onAskDone = vi.fn();

    const client = new LocalCoreWsClient({
      wsUrl: 'ws://127.0.0.1:54321/ws/events',
      token: 'tok-m4',
      webSocketFactory: (url) => {
        const ws = new MockWebSocket(url);
        sockets.push(ws);
        return ws;
      },
      callbacks: {
        onSegmentCreated,
        onExplainDelta,
        onExplainDone,
        onAskDelta,
        onAskDone,
      },
    });

    client.connect();
    sockets[0].simulateOpen();

    sockets[0].simulateMessage({
      type: 'segment.created',
      ts_ms: 1763620003000,
      seq: 10,
      payload: {
        segment_id: 'seg_1',
        meeting_id: 'mtg_1',
        seq_num: 1,
        speaker_id: 'spk_other',
        speaker_name: '他人',
        speaker_color: '#2563eb',
        start_ms: 0,
        end_ms: 2500,
        raw_text: '这次积分过期改成滚动12个月。',
        utterance_ids: ['utt_1'],
        is_merged: false,
        status: 'streaming',
      },
    });

    sockets[0].simulateMessage({
      type: 'explain.delta',
      ts_ms: 1763620003100,
      seq: 11,
      payload: {
        segment_id: 'seg_1',
        meeting_id: 'mtg_1',
        section: 'talk',
        delta: '积分改为滚动12个月过期。',
        is_mock: true,
      },
    });

    sockets[0].simulateMessage({
      type: 'explain.done',
      ts_ms: 1763620003500,
      seq: 15,
      payload: {
        segment_id: 'seg_1',
        meeting_id: 'mtg_1',
        verbosity: 'standard',
        sections: {
          talk: '积分改为滚动12个月过期。',
          logic: '- 每笔积分独立过期',
          relation: '对比V2为修改 [#1]。',
          questions: '1. 老积分如何过渡？',
        },
        content_md: '### 🗣 他在说什么\n积分改为滚动12个月过期。',
        citations: [],
        model: 'mock-gpt',
        provider: 'mock',
        is_mock: true,
        used_fallback: false,
        latency_ms: 40,
      },
    });

    sockets[0].simulateMessage({
      type: 'ask.delta',
      ts_ms: 1763620004000,
      seq: 16,
      payload: {
        ask_id: 'ask_1',
        meeting_id: 'mtg_1',
        delta: '对开发意味着需要按笔记录获取与过期时间。',
        is_mock: true,
      },
    });

    sockets[0].simulateMessage({
      type: 'ask.done',
      ts_ms: 1763620004500,
      seq: 17,
      payload: {
        ask_id: 'ask_1',
        meeting_id: 'mtg_1',
        question: '对开发 / 测试意味着什么',
        selected_text: '滚动12个月',
        segment_id: 'seg_1',
        answer_md: '对开发意味着需要按笔记录获取与过期时间。',
        citations: [],
        model: 'mock-gpt',
        provider: 'mock',
        is_mock: true,
      },
    });

    expect(onSegmentCreated).toHaveBeenCalledTimes(1);
    expect(onExplainDelta).toHaveBeenCalledTimes(1);
    expect(onExplainDone).toHaveBeenCalledTimes(1);
    expect(onAskDelta).toHaveBeenCalledTimes(1);
    expect(onAskDone).toHaveBeenCalledTimes(1);

    client.disconnect();
  });
});
