import type {
  ControlAction,
  MeetingSourceMode,
  WsAskDeltaPayload,
  WsAskDonePayload,
  WsControlPayload,
  WsEnvelope,
  WsErrorPayload,
  WsEventType,
  WsExplainDeltaPayload,
  WsExplainDonePayload,
  WsPingPongPayload,
  WsSegmentCreatedPayload,
  WsSpeakerUpdatedPayload,
  WsStatusPayload,
  WsTranscriptFinalPayload,
  WsTranscriptPartialPayload,
  WsUtteranceSpeakerUpdatedPayload,
} from '../types/contract';

export interface SendControlOptions {
  meeting_title?: string;
  kb_ids?: string[];
  mic_enabled?: boolean;
  source_mode?: MeetingSourceMode;
}

export type WsConnectionState =
  | 'disconnected'
  | 'connecting'
  | 'connected'
  | 'reconnecting'
  | 'auth_failed';

export interface WebSocketLike {
  readonly readyState: number;
  send(data: string): void;
  close(code?: number, reason?: string): void;
  onopen: ((event: unknown) => void) | null;
  onmessage: ((event: { data: unknown }) => void) | null;
  onerror: ((event: unknown) => void) | null;
  onclose: ((event: { code: number; reason?: string }) => void) | null;
}

export type WebSocketFactory = (url: string) => WebSocketLike;

export interface WsClientCallbacks {
  onConnectionStateChange?: (state: WsConnectionState) => void;
  /**
   * M21-FE-004: 每次成功建立连接（首次连接也计）后触发。
   * generation 从 1 递增，每次成功重连必为新代次；isReconnect 表示此前已有成功连接。
   * envelope.seq 只在单连接内有效（重连后重新计数），不可当作跨连接游标。
   */
  onConnectionOpened?: (generation: number, isReconnect: boolean) => void;
  onStatus?: (payload: WsStatusPayload, envelope: WsEnvelope<'status', WsStatusPayload>) => void;
  onTranscriptPartial?: (
    payload: WsTranscriptPartialPayload,
    envelope: WsEnvelope<'transcript.partial', WsTranscriptPartialPayload>,
  ) => void;
  onTranscriptFinal?: (
    payload: WsTranscriptFinalPayload,
    envelope: WsEnvelope<'transcript.final', WsTranscriptFinalPayload>,
  ) => void;
  onSegmentCreated?: (
    payload: WsSegmentCreatedPayload,
    envelope: WsEnvelope<'segment.created', WsSegmentCreatedPayload>,
  ) => void;
  onExplainDelta?: (
    payload: WsExplainDeltaPayload,
    envelope: WsEnvelope<'explain.delta', WsExplainDeltaPayload>,
  ) => void;
  onExplainDone?: (
    payload: WsExplainDonePayload,
    envelope: WsEnvelope<'explain.done', WsExplainDonePayload>,
  ) => void;
  onAskDelta?: (
    payload: WsAskDeltaPayload,
    envelope: WsEnvelope<'ask.delta', WsAskDeltaPayload>,
  ) => void;
  onAskDone?: (
    payload: WsAskDonePayload,
    envelope: WsEnvelope<'ask.done', WsAskDonePayload>,
  ) => void;
  onUtteranceSpeakerUpdated?: (
    payload: WsUtteranceSpeakerUpdatedPayload,
    envelope: WsEnvelope<
      'utterance.speaker_updated',
      WsUtteranceSpeakerUpdatedPayload
    >,
  ) => void;
  onSpeakerUpdated?: (
    payload: WsSpeakerUpdatedPayload,
    envelope: WsEnvelope<'speaker.updated', WsSpeakerUpdatedPayload>,
  ) => void;
  onPong?: (latencyMs: number, envelope: WsEnvelope<'pong', WsPingPongPayload>) => void;
  onServerError?: (payload: WsErrorPayload, envelope: WsEnvelope<'error', WsErrorPayload>) => void;
  onMessage?: (envelope: WsEnvelope) => void;
}

export interface WsClientOptions {
  wsUrl: string;
  token: string;
  heartbeatIntervalMs?: number;
  reconnectBaseDelayMs?: number;
  reconnectMaxDelayMs?: number;
  webSocketFactory?: WebSocketFactory;
  callbacks?: WsClientCallbacks;
}

const WS_OPEN_STATE = 1;
export const WS_CLOSE_UNAUTHORIZED = 4401;

export function buildAuthenticatedWsUrl(wsUrl: string, token: string): string {
  const parsed = new URL(wsUrl);
  parsed.searchParams.set('token', token);
  return parsed.toString();
}

export function isValidWsEnvelope(value: unknown): value is WsEnvelope {
  if (!value || typeof value !== 'object') {
    return false;
  }
  const obj = value as Record<string, unknown>;
  return (
    typeof obj.type === 'string' &&
    typeof obj.ts_ms === 'number' &&
    typeof obj.seq === 'number' &&
    'payload' in obj
  );
}

export class LocalCoreWsClient {
  private readonly wsUrl: string;
  private readonly token: string;
  private readonly heartbeatIntervalMs: number;
  private readonly reconnectBaseDelayMs: number;
  private readonly reconnectMaxDelayMs: number;
  private readonly webSocketFactory: WebSocketFactory;
  private readonly callbacks: WsClientCallbacks;

  private socket: WebSocketLike | null = null;
  private connectionState: WsConnectionState = 'disconnected';
  private heartbeatTimer: ReturnType<typeof setInterval> | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private reconnectAttempts = 0;
  private clientSeq = 0;
  private manuallyClosed = false;
  /** M21-FE-004: 连接代次（每次成功 onopen 自增，1 起）。 */
  private connectionGeneration = 0;
  private hasOpenedOnce = false;

  constructor(options: WsClientOptions) {
    this.wsUrl = options.wsUrl;
    this.token = options.token;
    this.heartbeatIntervalMs = options.heartbeatIntervalMs ?? 15000;
    this.reconnectBaseDelayMs = options.reconnectBaseDelayMs ?? 1000;
    this.reconnectMaxDelayMs = options.reconnectMaxDelayMs ?? 10000;
    this.webSocketFactory =
      options.webSocketFactory ?? ((url) => new WebSocket(url) as unknown as WebSocketLike);
    this.callbacks = options.callbacks ?? {};
  }

  getState(): WsConnectionState {
    return this.connectionState;
  }

  /** M21-FE-004: 当前连接代次。每次成功 onopen 自增；不得把单连接 seq 当跨连接游标。 */
  getConnectionGeneration(): number {
    return this.connectionGeneration;
  }

  connect(): void {
    this.manuallyClosed = false;
    this.clearReconnectTimer();
    this.openSocket(this.reconnectAttempts > 0 ? 'reconnecting' : 'connecting');
  }

  disconnect(): void {
    this.manuallyClosed = true;
    this.clearTimers();
    if (this.socket) {
      const current = this.socket;
      this.socket = null;
      current.onopen = null;
      current.onmessage = null;
      current.onerror = null;
      current.onclose = null;
      try {
        current.close(1000, 'client disconnect');
      } catch {
        // ignore close errors on already-closed socket
      }
    }
    this.setState('disconnected');
  }

  sendEnvelope<T extends WsEventType, P>(type: T, payload: P): WsEnvelope<T, P> {
    if (!this.socket || this.socket.readyState !== WS_OPEN_STATE) {
      throw new Error('WebSocket is not connected.');
    }

    this.clientSeq += 1;
    const envelope: WsEnvelope<T, P> = {
      type,
      ts_ms: Date.now(),
      seq: this.clientSeq,
      payload,
    };
    this.socket.send(JSON.stringify(envelope));
    return envelope;
  }

  sendPing(): WsEnvelope<'ping', WsPingPongPayload> {
    return this.sendEnvelope('ping', { client_ts_ms: Date.now() });
  }

  sendControl(
    action: ControlAction,
    meetingTitleOrOptions?: string | SendControlOptions,
  ): WsEnvelope<'control', WsControlPayload> {
    const payload: WsControlPayload = { action };
    if (typeof meetingTitleOrOptions === 'string') {
      const trimmed = meetingTitleOrOptions.trim();
      if (trimmed) {
        payload.meeting_title = trimmed;
      }
    } else if (meetingTitleOrOptions && typeof meetingTitleOrOptions === 'object') {
      const trimmed = meetingTitleOrOptions.meeting_title?.trim();
      if (trimmed) {
        payload.meeting_title = trimmed;
      }
      if (meetingTitleOrOptions.kb_ids && meetingTitleOrOptions.kb_ids.length > 0) {
        payload.kb_ids = meetingTitleOrOptions.kb_ids;
      }
      if (typeof meetingTitleOrOptions.mic_enabled === 'boolean') {
        payload.mic_enabled = meetingTitleOrOptions.mic_enabled;
      }
      if (meetingTitleOrOptions.source_mode) {
        payload.source_mode = meetingTitleOrOptions.source_mode;
      }
    }
    return this.sendEnvelope('control', payload);
  }

  private openSocket(initialState: WsConnectionState): void {
    if (this.socket) {
      try {
        this.socket.close();
      } catch {
        // ignore
      }
      this.socket = null;
    }

    this.setState(initialState);
    const fullUrl = buildAuthenticatedWsUrl(this.wsUrl, this.token);
    const ws = this.webSocketFactory(fullUrl);
    this.socket = ws;

    ws.onopen = () => {
      if (this.socket !== ws) {
        return;
      }
      this.reconnectAttempts = 0;
      this.connectionGeneration += 1;
      const isReconnect = this.hasOpenedOnce;
      this.hasOpenedOnce = true;
      this.setState('connected');
      this.startHeartbeat();
      this.callbacks.onConnectionOpened?.(this.connectionGeneration, isReconnect);
    };

    ws.onmessage = (event) => {
      if (this.socket !== ws) {
        return;
      }
      this.handleRawMessage(event.data);
    };

    ws.onerror = () => {
      // onclose will handle state transitions and reconnection
    };

    ws.onclose = (event) => {
      if (this.socket !== ws) {
        return;
      }
      this.socket = null;
      this.clearHeartbeatTimer();

      if (this.manuallyClosed) {
        this.setState('disconnected');
        return;
      }

      if (event.code === WS_CLOSE_UNAUTHORIZED) {
        this.setState('auth_failed');
        return;
      }

      this.scheduleReconnect();
    };
  }

  private handleRawMessage(rawData: unknown): void {
    if (typeof rawData !== 'string') {
      return;
    }

    let parsed: unknown;
    try {
      parsed = JSON.parse(rawData);
    } catch {
      return;
    }

    if (!isValidWsEnvelope(parsed)) {
      return;
    }

    this.callbacks.onMessage?.(parsed);

    if (parsed.type === 'status') {
      this.callbacks.onStatus?.(
        parsed.payload as WsStatusPayload,
        parsed as WsEnvelope<'status', WsStatusPayload>,
      );
      return;
    }

    if (parsed.type === 'transcript.partial') {
      this.callbacks.onTranscriptPartial?.(
        parsed.payload as WsTranscriptPartialPayload,
        parsed as WsEnvelope<'transcript.partial', WsTranscriptPartialPayload>,
      );
      return;
    }

    if (parsed.type === 'transcript.final') {
      this.callbacks.onTranscriptFinal?.(
        parsed.payload as WsTranscriptFinalPayload,
        parsed as WsEnvelope<'transcript.final', WsTranscriptFinalPayload>,
      );
      return;
    }

    if (parsed.type === 'segment.created') {
      this.callbacks.onSegmentCreated?.(
        parsed.payload as WsSegmentCreatedPayload,
        parsed as WsEnvelope<'segment.created', WsSegmentCreatedPayload>,
      );
      return;
    }

    if (parsed.type === 'explain.delta') {
      this.callbacks.onExplainDelta?.(
        parsed.payload as WsExplainDeltaPayload,
        parsed as WsEnvelope<'explain.delta', WsExplainDeltaPayload>,
      );
      return;
    }

    if (parsed.type === 'explain.done') {
      this.callbacks.onExplainDone?.(
        parsed.payload as WsExplainDonePayload,
        parsed as WsEnvelope<'explain.done', WsExplainDonePayload>,
      );
      return;
    }

    if (parsed.type === 'ask.delta') {
      this.callbacks.onAskDelta?.(
        parsed.payload as WsAskDeltaPayload,
        parsed as WsEnvelope<'ask.delta', WsAskDeltaPayload>,
      );
      return;
    }

    if (parsed.type === 'ask.done') {
      this.callbacks.onAskDone?.(
        parsed.payload as WsAskDonePayload,
        parsed as WsEnvelope<'ask.done', WsAskDonePayload>,
      );
      return;
    }

    if (parsed.type === 'utterance.speaker_updated') {
      this.callbacks.onUtteranceSpeakerUpdated?.(
        parsed.payload as WsUtteranceSpeakerUpdatedPayload,
        parsed as WsEnvelope<
          'utterance.speaker_updated',
          WsUtteranceSpeakerUpdatedPayload
        >,
      );
      return;
    }

    if (parsed.type === 'speaker.updated') {
      this.callbacks.onSpeakerUpdated?.(
        parsed.payload as WsSpeakerUpdatedPayload,
        parsed as WsEnvelope<'speaker.updated', WsSpeakerUpdatedPayload>,
      );
      return;
    }

    if (parsed.type === 'ping') {
      const payload = (parsed.payload ?? {}) as Partial<WsPingPongPayload>;
      const clientTs = typeof payload.client_ts_ms === 'number' ? payload.client_ts_ms : Date.now();
      try {
        this.sendEnvelope('pong', { client_ts_ms: clientTs });
      } catch {
        // ignore if socket closed mid-frame
      }
      return;
    }

    if (parsed.type === 'pong') {
      const payload = (parsed.payload ?? {}) as Partial<WsPingPongPayload>;
      const clientTs = typeof payload.client_ts_ms === 'number' ? payload.client_ts_ms : Date.now();
      const latencyMs = Math.max(0, Date.now() - clientTs);
      this.callbacks.onPong?.(latencyMs, parsed as WsEnvelope<'pong', WsPingPongPayload>);
      return;
    }

    if (parsed.type === 'error') {
      this.callbacks.onServerError?.(
        parsed.payload as WsErrorPayload,
        parsed as WsEnvelope<'error', WsErrorPayload>,
      );
    }
  }

  private startHeartbeat(): void {
    this.clearHeartbeatTimer();
    this.heartbeatTimer = setInterval(() => {
      if (this.socket && this.socket.readyState === WS_OPEN_STATE) {
        try {
          this.sendPing();
        } catch {
          // ignore send errors during teardown
        }
      }
    }, this.heartbeatIntervalMs);
  }

  private scheduleReconnect(): void {
    this.clearReconnectTimer();
    this.reconnectAttempts += 1;
    this.setState('reconnecting');

    const delay = Math.min(
      this.reconnectMaxDelayMs,
      this.reconnectBaseDelayMs * Math.pow(2, this.reconnectAttempts - 1),
    );

    this.reconnectTimer = setTimeout(() => {
      if (!this.manuallyClosed) {
        this.openSocket('reconnecting');
      }
    }, delay);
  }

  private clearHeartbeatTimer(): void {
    if (this.heartbeatTimer !== null) {
      clearInterval(this.heartbeatTimer);
      this.heartbeatTimer = null;
    }
  }

  private clearReconnectTimer(): void {
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
  }

  private clearTimers(): void {
    this.clearHeartbeatTimer();
    this.clearReconnectTimer();
  }

  private setState(next: WsConnectionState): void {
    if (this.connectionState !== next) {
      this.connectionState = next;
      this.callbacks.onConnectionStateChange?.(next);
    }
  }
}
