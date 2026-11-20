import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  buildAuthenticatedWsUrl,
  LocalCoreWsClient,
  WS_CLOSE_UNAUTHORIZED,
  type WebSocketLike,
} from '../src/services/wsClient';

class MockWebSocket implements WebSocketLike {
  readyState = 0; // CONNECTING
  sent: string[] = [];
  closedWith: { code?: number; reason?: string } | null = null;
  onopen: ((event: unknown) => void) | null = null;
  onmessage: ((event: { data: unknown }) => void) | null = null;
  onerror: ((event: unknown) => void) | null = null;
  onclose: ((event: { code: number; reason?: string }) => void) | null = null;

  constructor(public readonly url: string) {}

  send(data: string): void {
    this.sent.push(data);
  }

  close(code?: number, reason?: string): void {
    this.readyState = 3;
    this.closedWith = { code, reason };
  }

  simulateOpen(): void {
    this.readyState = 1;
    this.onopen?.({});
  }

  simulateMessage(data: unknown): void {
    this.onmessage?.({ data: typeof data === 'string' ? data : JSON.stringify(data) });
  }

  simulateClose(code: number, reason = ''): void {
    this.readyState = 3;
    this.onclose?.({ code, reason });
  }
}

describe('LocalCoreWsClient', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('appends token query parameter to /ws/events URL', () => {
    const url = buildAuthenticatedWsUrl('ws://127.0.0.1:54321/ws/events', 'secret-tok');
    expect(url).toBe('ws://127.0.0.1:54321/ws/events?token=secret-tok');
  });

  it('handles status envelopes, 15s ping/pong heartbeat, and control commands', () => {
    const sockets: MockWebSocket[] = [];
    const states: string[] = [];
    const onStatus = vi.fn();
    const onPong = vi.fn();

    const client = new LocalCoreWsClient({
      wsUrl: 'ws://127.0.0.1:54321/ws/events',
      token: 'tok-12345',
      heartbeatIntervalMs: 15000,
      webSocketFactory: (url) => {
        const ws = new MockWebSocket(url);
        sockets.push(ws);
        return ws;
      },
      callbacks: {
        onConnectionStateChange: (s) => states.push(s),
        onStatus,
        onPong,
      },
    });

    client.connect();
    expect(sockets).toHaveLength(1);
    expect(sockets[0].url).toBe('ws://127.0.0.1:54321/ws/events?token=tok-12345');

    sockets[0].simulateOpen();
    expect(client.getState()).toBe('connected');

    // Receive initial status push
    sockets[0].simulateMessage({
      type: 'status',
      ts_ms: Date.now(),
      seq: 1,
      payload: {
        state: 'idle',
        backend_ready: true,
        ws_connected: true,
        audio_levels: { loopback: 0.0, mic: 0.0 },
        error: null,
      },
    });
    expect(onStatus).toHaveBeenCalledTimes(1);
    expect(onStatus.mock.calls[0][0].state).toBe('idle');

    // Trigger control commands (start -> pause -> stop)
    const startEnv = client.sendControl('start', '需求评审会');
    const pauseEnv = client.sendControl('pause');
    const stopEnv = client.sendControl('stop');

    expect(startEnv.seq).toBe(1);
    expect(pauseEnv.seq).toBe(2);
    expect(stopEnv.seq).toBe(3);

    expect(JSON.parse(sockets[0].sent[0])).toMatchObject({
      type: 'control',
      seq: 1,
      payload: { action: 'start', meeting_title: '需求评审会' },
    });
    expect(JSON.parse(sockets[0].sent[1])).toMatchObject({
      type: 'control',
      seq: 2,
      payload: { action: 'pause' },
    });
    expect(JSON.parse(sockets[0].sent[2])).toMatchObject({
      type: 'control',
      seq: 3,
      payload: { action: 'stop' },
    });

    // Advance 15s -> automatic heartbeat ping
    vi.advanceTimersByTime(15000);
    expect(sockets[0].sent).toHaveLength(4);
    const pingFrame = JSON.parse(sockets[0].sent[3]);
    expect(pingFrame.type).toBe('ping');
    expect(typeof pingFrame.payload.client_ts_ms).toBe('number');

    // Simulate server pong response
    sockets[0].simulateMessage({
      type: 'pong',
      ts_ms: Date.now(),
      seq: 2,
      payload: { client_ts_ms: pingFrame.payload.client_ts_ms },
    });
    expect(onPong).toHaveBeenCalledTimes(1);

    // Server-initiated ping -> client replies pong
    sockets[0].simulateMessage({
      type: 'ping',
      ts_ms: Date.now(),
      seq: 3,
      payload: { client_ts_ms: 1700000000000 },
    });
    expect(JSON.parse(sockets[0].sent[4])).toMatchObject({
      type: 'pong',
      payload: { client_ts_ms: 1700000000000 },
    });

    client.disconnect();
    expect(states).toContain('connected');
    expect(client.getState()).toBe('disconnected');
  });

  it('reconnects on unexpected close and stops on 4401 UNAUTHORIZED', () => {
    const sockets: MockWebSocket[] = [];
    const client = new LocalCoreWsClient({
      wsUrl: 'ws://127.0.0.1:54321/ws/events',
      token: 'tok-xyz',
      reconnectBaseDelayMs: 500,
      webSocketFactory: (url) => {
        const ws = new MockWebSocket(url);
        sockets.push(ws);
        return ws;
      },
    });

    client.connect();
    sockets[0].simulateOpen();

    // Unexpected drop triggers reconnect
    sockets[0].simulateClose(1006, 'abnormal closure');
    expect(client.getState()).toBe('reconnecting');

    vi.advanceTimersByTime(500);
    expect(sockets).toHaveLength(2);

    // 4401 auth failure must NOT schedule reconnect
    sockets[1].simulateClose(WS_CLOSE_UNAUTHORIZED, 'unauthorized');
    expect(client.getState()).toBe('auth_failed');

    vi.advanceTimersByTime(10000);
    expect(sockets).toHaveLength(2);
  });
});
