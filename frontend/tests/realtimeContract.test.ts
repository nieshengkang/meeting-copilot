import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiClientError, LocalCoreApiClient } from '../src/services/apiClient';
import { LocalCoreWsClient, type WebSocketLike } from '../src/services/wsClient';
import { DEFAULT_APP_SETTINGS } from '../src/types/contract';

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
    this.onmessage?.({ data: typeof data === 'string' ? data : JSON.stringify(data) });
  }
}

describe('Contract 03 — LocalCoreApiClient (Audio, Meetings, Speakers, Replay)', () => {
  const token = 'c'.repeat(64);
  const baseUrl = 'http://127.0.0.1:54321';

  it('fetches audio devices from GET /api/v1/audio/devices with X-MC-Token', async () => {
    const fetchMock = vi.fn(async () =>
      mockJsonResponse({
        outputs: [
          {
            id: 'default',
            name: '跟随系统默认输出设备',
            is_default: true,
            is_loopback: true,
            sample_rate: 48000,
            channels: 2,
          },
        ],
        inputs: [
          {
            id: 'default',
            name: '跟随系统默认麦克风',
            is_default: true,
            is_loopback: false,
            sample_rate: 48000,
            channels: 1,
          },
        ],
        backend: 'mock',
        is_mock: true,
      }),
    );

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });
    const res = await client.getAudioDevices();

    expect(res.is_mock).toBe(true);
    expect(res.backend).toBe('mock');
    expect(res.outputs).toHaveLength(1);
    expect(res.inputs).toHaveLength(1);

    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`${baseUrl}/api/v1/audio/devices`);
    expect(init.method).toBe('GET');
    expect((init.headers as Record<string, string>)['X-MC-Token']).toBe(token);
  });

  it('fetches current meeting and utterances (supports items / utterances / raw array)', async () => {
    const sampleUtterance = {
      utterance_id: 'utt_1',
      meeting_id: 'mtg_1',
      speaker_id: 'spk_other',
      speaker_name: '他人',
      speaker_color: '#2563eb',
      channel: 'loopback',
      text: '这次积分过期改成滚动12个月。',
      start_ms: 1200,
      end_ms: 2500,
      is_mock: true,
    };

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        mockJsonResponse({
          meeting: {
            id: 'mtg_1',
            title: '会员积分 V3 评审',
            status: 'active',
            source_mode: 'mock',
            duration_s: 42,
            is_mock: true,
          },
        }),
      )
      .mockResolvedValueOnce(mockJsonResponse({ items: [sampleUtterance] }))
      .mockResolvedValueOnce(mockJsonResponse({ utterances: [sampleUtterance] }))
      .mockResolvedValueOnce(mockJsonResponse([sampleUtterance]));

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });

    const current = await client.getCurrentMeeting();
    expect(current.meeting?.id).toBe('mtg_1');

    const fromItems = await client.getMeetingUtterances('mtg_1');
    const fromUtterances = await client.getMeetingUtterances('mtg_1');
    const fromArray = await client.getMeetingUtterances('mtg_1');

    expect(fromItems).toHaveLength(1);
    expect(fromUtterances).toHaveLength(1);
    expect(fromArray).toHaveLength(1);
    expect(fromItems[0].utterance_id).toBe('utt_1');
  });

  it('renames a speaker via PATCH /api/v1/speakers/{id}', async () => {
    const fetchMock = vi.fn(async () =>
      mockJsonResponse({
        id: 'spk_other',
        name: '产品-张三',
        role: 'other',
        color: '#2563eb',
      }),
    );

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });
    const updated = await client.renameSpeaker('spk_other', '  产品-张三  ');

    expect(updated.name).toBe('产品-张三');
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`${baseUrl}/api/v1/speakers/spk_other`);
    expect(init.method).toBe('PATCH');
    expect((init.headers as Record<string, string>)['X-MC-Token']).toBe(token);
    expect(JSON.parse(String(init.body))).toEqual({ name: '产品-张三' });
  });

  it('uploads replay file via FormData to POST /api/v1/meetings/replay without hardcoded Content-Type', async () => {
    const fetchMock = vi.fn(async () =>
      mockJsonResponse(
        {
          meeting_id: 'mtg_replay_1',
          source_mode: 'replay',
          is_mock: true,
          frame_count: 50,
          duration_ms: 2000,
        },
        202,
      ),
    );

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });
    const wavFile = new File([new Uint8Array([0, 1, 2, 3])], 'demo.wav', {
      type: 'audio/wav',
    });

    const result = await client.startReplayMeeting(wavFile, {
      meetingTitle: '积分回放演示',
      channel: 'loopback',
      speed: 2.0,
    });

    expect(result.meeting_id).toBe('mtg_replay_1');
    expect(result.is_mock).toBe(true);
    expect(result.frame_count).toBe(50);

    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`${baseUrl}/api/v1/meetings/replay`);
    expect(init.method).toBe('POST');
    const headers = init.headers as Record<string, string>;
    expect(headers['X-MC-Token']).toBe(token);
    expect(headers['Content-Type']).toBeUndefined();
    expect(init.body).toBeInstanceOf(FormData);

    const form = init.body as FormData;
    expect((form.get('file') as File).name).toBe('demo.wav');
    expect(form.get('meeting_title')).toBe('积分回放演示');
    expect(form.get('channel')).toBe('loopback');
    expect(form.get('speed')).toBe('2');
  });

  it('parses Contract 03 error codes and persists non-sensitive asr.app_id in PUT /api/v1/settings', async () => {
    const updatedSettings = {
      ...DEFAULT_APP_SETTINGS,
      asr: {
        ...DEFAULT_APP_SETTINGS.asr,
        provider: 'tencent',
        app_id: '1250001234',
      },
    };

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(mockJsonResponse(updatedSettings))
      .mockResolvedValueOnce(
        mockJsonResponse(
          {
            error: {
              code: 'MEETING_ALREADY_ACTIVE',
              message: 'Another meeting is active',
            },
          },
          409,
        ),
      )
      .mockResolvedValueOnce(
        mockJsonResponse(
          {
            error: {
              code: 'UNSUPPORTED_AUDIO_FORMAT',
              message: 'Only PCM .wav or .json script is supported',
            },
          },
          400,
        ),
      );

    const client = new LocalCoreApiClient({ baseUrl, token, fetchFn: fetchMock });
    const saved = await client.updateSettings(updatedSettings);
    expect(saved.asr.app_id).toBe('1250001234');

    const badFile = new File(['bad'], 'sample.wav');
    await expect(client.startReplayMeeting(badFile)).rejects.toMatchObject({
      status: 409,
      code: 'MEETING_ALREADY_ACTIVE',
    });

    try {
      await client.startReplayMeeting(badFile);
      expect.fail('Expected ApiClientError');
    } catch (err) {
      expect(err).toBeInstanceOf(ApiClientError);
      expect((err as ApiClientError).code).toBe('UNSUPPORTED_AUDIO_FORMAT');
    }
  });
});

describe('Contract 03 — LocalCoreWsClient (enhanced status, transcript.partial/final, control)', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('dispatches enhanced status, transcript.partial, transcript.final and sends M3 control payloads', () => {
    const sockets: MockWebSocket[] = [];
    const onStatus = vi.fn();
    const onTranscriptPartial = vi.fn();
    const onTranscriptFinal = vi.fn();

    const client = new LocalCoreWsClient({
      wsUrl: 'ws://127.0.0.1:54321/ws/events',
      token: 'tok-m3',
      webSocketFactory: (url) => {
        const ws = new MockWebSocket(url);
        sockets.push(ws);
        return ws;
      },
      callbacks: {
        onStatus,
        onTranscriptPartial,
        onTranscriptFinal,
      },
    });

    client.connect();
    sockets[0].simulateOpen();

    // Enhanced Contract 03 status event
    sockets[0].simulateMessage({
      type: 'status',
      ts_ms: 1763620000000,
      seq: 2,
      payload: {
        state: 'listening',
        backend_ready: true,
        ws_connected: true,
        meeting_id: 'mtg_100',
        meeting_title: '会员积分 V3 评审',
        elapsed_ms: 12400,
        source_mode: 'mock',
        is_mock: true,
        mic_enabled: true,
        silence_warning: false,
        audio_levels: { loopback: 0.42, mic: 0.05 },
        asr_status: { loopback: 'connected', mic: 'connected' },
        error: null,
      },
    });

    expect(onStatus).toHaveBeenCalledTimes(1);
    expect(onStatus.mock.calls[0][0]).toMatchObject({
      meeting_id: 'mtg_100',
      elapsed_ms: 12400,
      is_mock: true,
      silence_warning: false,
      asr_status: { loopback: 'connected', mic: 'connected' },
    });

    // transcript.partial
    sockets[0].simulateMessage({
      type: 'transcript.partial',
      ts_ms: 1763620001200,
      seq: 3,
      payload: {
        meeting_id: 'mtg_100',
        channel: 'loopback',
        speaker_id: 'spk_other',
        speaker_name: '他人',
        speaker_color: '#2563eb',
        text: '这次积分过期改成滚动',
        start_ms: 1200,
        is_mock: true,
      },
    });
    expect(onTranscriptPartial).toHaveBeenCalledTimes(1);
    expect(onTranscriptPartial.mock.calls[0][0].text).toBe('这次积分过期改成滚动');

    // transcript.final
    sockets[0].simulateMessage({
      type: 'transcript.final',
      ts_ms: 1763620002500,
      seq: 4,
      payload: {
        utterance_id: 'utt_1',
        meeting_id: 'mtg_100',
        channel: 'loopback',
        speaker_id: 'spk_other',
        speaker_name: '他人',
        speaker_color: '#2563eb',
        text: '这次积分过期改成滚动12个月。',
        start_ms: 1200,
        end_ms: 2500,
        is_mock: true,
      },
    });
    expect(onTranscriptFinal).toHaveBeenCalledTimes(1);
    expect(onTranscriptFinal.mock.calls[0][0].utterance_id).toBe('utt_1');

    // M3 control actions: start with options, pause, resume, toggle_mic, stop
    client.sendControl('start', {
      meeting_title: '积分 V3',
      mic_enabled: false,
      kb_ids: ['kb_default'],
    });
    client.sendControl('pause');
    client.sendControl('resume');
    client.sendControl('toggle_mic', { mic_enabled: true });
    client.sendControl('stop');

    const sentPayloads = sockets[0].sent.map((raw) => JSON.parse(raw).payload);
    expect(sentPayloads).toEqual([
      {
        action: 'start',
        meeting_title: '积分 V3',
        mic_enabled: false,
        kb_ids: ['kb_default'],
      },
      { action: 'pause' },
      { action: 'resume' },
      { action: 'toggle_mic', mic_enabled: true },
      { action: 'stop' },
    ]);

    client.disconnect();
  });
});
