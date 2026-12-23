import { create } from 'zustand';
import { LocalCoreApiClient } from '../services/apiClient';
import { getCopilotBridge } from '../services/bridgeClient';
import {
  LocalCoreWsClient,
  type SendControlOptions,
  type WsConnectionState,
} from '../services/wsClient';
import type {
  AppStatusSnapshot,
  BackendConnectionInfo,
  CopilotBridgeApi,
  RuntimeProfile,
} from '../types/bridge';
import type {
  ControlAction,
  WsAskDeltaPayload,
  WsAskDonePayload,
  WsEnvelope,
  WsErrorPayload,
  WsExplainDeltaPayload,
  WsExplainDonePayload,
  WsSegmentCreatedPayload,
  WsStatusPayload,
  WsTranscriptFinalPayload,
  WsTranscriptPartialPayload,
} from '../types/contract';
import { useMeetingStore } from './meetingStore';

export function resolveActiveRuntimeProfile(
  serverStatus?: WsStatusPayload | null,
  appStatus?: AppStatusSnapshot | null,
  connection?: BackendConnectionInfo | null,
): RuntimeProfile {
  const candidate =
    serverStatus?.runtime_profile ??
    appStatus?.runtimeProfile ??
    connection?.runtimeProfile;
  return candidate === 'production' ? 'production' : 'development';
}

export interface WsEventLogEntry {
  id: string;
  direction: 'in' | 'out';
  type: string;
  ts_ms: number;
  seq: number;
  summary: string;
  raw: unknown;
}

export interface ConnectionStoreState {
  bridgeAvailable: boolean;
  connection: BackendConnectionInfo | null;
  appStatus: AppStatusSnapshot | null;
  wsState: WsConnectionState;
  /** M21-FE-004: 成功连接代次（每次 onopen 递增，含重连）；0 = 尚未连接。 */
  connectionGeneration: number;
  serverStatus: WsStatusPayload | null;
  heartbeatLatencyMs: number | null;
  lastWsError: WsErrorPayload | null;
  eventLog: WsEventLogEntry[];
  apiClient: LocalCoreApiClient | null;
  wsClient: LocalCoreWsClient | null;
  unsubscribeBridge: (() => void) | null;

  initialize: (bridgeOverride?: CopilotBridgeApi | null) => Promise<void>;
  refreshConnection: (bridgeOverride?: CopilotBridgeApi | null) => Promise<void>;
  restartBackend: (bridgeOverride?: CopilotBridgeApi | null) => Promise<void>;
  sendControl: (
    action: ControlAction,
    meetingTitleOrOptions?: string | SendControlOptions,
  ) => void;
  sendPing: () => void;
  clearEventLog: () => void;
  teardown: () => void;
}

const MAX_LOG_ENTRIES = 40;

function appendLog(
  current: WsEventLogEntry[],
  entry: Omit<WsEventLogEntry, 'id'>,
): WsEventLogEntry[] {
  const next: WsEventLogEntry = {
    ...entry,
    id: `${entry.direction}-${entry.type}-${entry.ts_ms}-${Math.random().toString(36).slice(2, 7)}`,
  };
  return [next, ...current].slice(0, MAX_LOG_ENTRIES);
}

function summarizeIncoming(envelope: WsEnvelope): string {
  if (envelope.type === 'status') {
    const p = envelope.payload as Partial<WsStatusPayload>;
    return `状态回执: state=${String(p.state ?? 'unknown')}, backend_ready=${String(p.backend_ready)}`;
  }
  if (envelope.type === 'transcript.partial') {
    const p = envelope.payload as Partial<WsTranscriptPartialPayload>;
    return `转写草稿 [${String(p.channel ?? '')}] ${String(p.speaker_name ?? '')}: ${String(p.text ?? '').slice(0, 40)}`;
  }
  if (envelope.type === 'transcript.final') {
    const p = envelope.payload as Partial<WsTranscriptFinalPayload>;
    return `转写定稿 [${String(p.channel ?? '')}] ${String(p.speaker_name ?? '')}: ${String(p.text ?? '').slice(0, 40)}`;
  }
  if (envelope.type === 'segment.created') {
    const p = envelope.payload as Partial<WsSegmentCreatedPayload>;
    return `语义成段 #${String(p.seq_num ?? '')} (${String(p.segment_id ?? '')}): ${String(p.raw_text ?? '').slice(0, 32)}`;
  }
  if (envelope.type === 'explain.delta') {
    const p = envelope.payload as Partial<WsExplainDeltaPayload>;
    return `解释流式 [${String(p.section ?? '')}] (${String(p.segment_id ?? '')}): ${String(p.delta ?? '').slice(0, 32)}`;
  }
  if (envelope.type === 'explain.done') {
    const p = envelope.payload as Partial<WsExplainDonePayload>;
    return `解释定稿 (${String(p.segment_id ?? '')})`;
  }
  if (envelope.type === 'ask.delta') {
    const p = envelope.payload as Partial<WsAskDeltaPayload>;
    return `追问流式 (${String(p.ask_id ?? '')}): ${String(p.delta ?? '').slice(0, 32)}`;
  }
  if (envelope.type === 'ask.done') {
    const p = envelope.payload as Partial<WsAskDonePayload>;
    return `追问完成 (${String(p.ask_id ?? '')})`;
  }
  if (envelope.type === 'pong') {
    return '心跳响应 (pong)';
  }
  if (envelope.type === 'error') {
    const p = envelope.payload as Partial<WsErrorPayload>;
    return `错误 [${String(p.code ?? 'ERROR')}]: ${String(p.message ?? '')}`;
  }
  return `事件: ${envelope.type}`;
}

export const useConnectionStore = create<ConnectionStoreState>((set, get) => {
  const connectClientsIfReady = (conn: BackendConnectionInfo) => {
    const existingConn = get().connection;
    const existingWs = get().wsClient;
    const sameEndpoint =
      existingConn?.baseUrl === conn.baseUrl &&
      existingConn?.wsUrl === conn.wsUrl &&
      existingConn?.token === conn.token;

    if (conn.state !== 'ready' || !conn.baseUrl || !conn.wsUrl) {
      if (existingWs) {
        existingWs.disconnect();
      }
      set({
        connection: conn,
        apiClient: null,
        wsClient: null,
        wsState: 'disconnected',
      });
      return;
    }

    if (sameEndpoint && existingWs && get().apiClient) {
      set({ connection: conn });
      return;
    }

    if (existingWs) {
      existingWs.disconnect();
    }

    const apiClient = new LocalCoreApiClient({
      baseUrl: conn.baseUrl,
      token: conn.token,
    });

    const wsClient = new LocalCoreWsClient({
      wsUrl: conn.wsUrl,
      token: conn.token,
      heartbeatIntervalMs: 15000,
      callbacks: {
        onConnectionStateChange: (wsState) => {
          set({ wsState });
          if (wsState === 'disconnected') {
            useMeetingStore.getState().handleConnectionLost();
          }
        },
        onConnectionOpened: () => {
          // M21-FE-004: 每次成功 onopen 建立连接代次（跨 LocalCoreWsClient 重建也单调）。
          const nextGeneration = get().connectionGeneration + 1;
          set({ connectionGeneration: nextGeneration });
          useMeetingStore.getState().handleConnectionOpened(nextGeneration);
        },
        onStatus: (payload) => {
          set({ serverStatus: payload, lastWsError: null });
          const meetingStore = useMeetingStore.getState();
          const previous = {
            meetingId: meetingStore.meetingId,
            meetingState: meetingStore.meetingState,
          };
          meetingStore.handleStatusEvent(payload);
          // M21-FE-004: 连接恢复先收到 status — 只有重连 pending 时才由 meetingStore 校验当前会议并补拉。
          void meetingStore.reconcileAfterReconnect(payload, apiClient, previous);
        },
        onTranscriptPartial: (payload) => {
          useMeetingStore.getState().handleTranscriptPartial(payload);
        },
        onTranscriptFinal: (payload) => {
          useMeetingStore.getState().handleTranscriptFinal(payload);
        },
        onSegmentCreated: (payload) => {
          useMeetingStore.getState().handleSegmentCreated(payload);
        },
        onExplainDelta: (payload) => {
          useMeetingStore.getState().handleExplainDelta(payload);
        },
        onExplainDone: (payload) => {
          useMeetingStore.getState().handleExplainDone(payload);
        },
        onAskDelta: (payload) => {
          useMeetingStore.getState().handleAskDelta(payload);
        },
        onAskDone: (payload) => {
          useMeetingStore.getState().handleAskDone(payload);
        },
        onUtteranceSpeakerUpdated: (payload) => {
          useMeetingStore.getState().handleUtteranceSpeakerUpdated(payload);
        },
        onSpeakerUpdated: (payload) => {
          useMeetingStore.getState().handleSpeakerUpdated(payload);
        },
        onPong: (latencyMs) => {
          set({ heartbeatLatencyMs: latencyMs });
        },
        onServerError: (payload) => {
          set({ lastWsError: payload });
          useMeetingStore.getState().handleWsError(payload);
        },
        onMessage: (envelope) => {
          set((state) => ({
            eventLog: appendLog(state.eventLog, {
              direction: 'in',
              type: envelope.type,
              ts_ms: envelope.ts_ms,
              seq: envelope.seq,
              summary: summarizeIncoming(envelope),
              raw: envelope,
            }),
          }));
        },
      },
    });

    set({
      connection: conn,
      apiClient,
      wsClient,
      lastWsError: null,
    });

    wsClient.connect();
  };

  return {
    bridgeAvailable: false,
    connection: null,
    appStatus: null,
    wsState: 'disconnected',
    connectionGeneration: 0,
    serverStatus: null,
    heartbeatLatencyMs: null,
    lastWsError: null,
    eventLog: [],
    apiClient: null,
    wsClient: null,
    unsubscribeBridge: null,

    initialize: async (bridgeOverride) => {
      const bridge = bridgeOverride !== undefined ? bridgeOverride : getCopilotBridge();
      if (!bridge) {
        set({ bridgeAvailable: false });
        return;
      }

      const prevUnsub = get().unsubscribeBridge;
      if (prevUnsub) {
        prevUnsub();
      }

      const unsubscribe = bridge.onBackendStatusChange((status) => {
        set({ appStatus: status });
        if (status.backendReady) {
          void get().refreshConnection(bridge);
        } else if (status.backendState === 'error' || status.backendState === 'stopped') {
          const existingWs = get().wsClient;
          if (existingWs) {
            existingWs.disconnect();
          }
          set({ wsState: 'disconnected' });
        }
      });

      set({
        bridgeAvailable: true,
        unsubscribeBridge: unsubscribe,
      });

      await get().refreshConnection(bridge);
    },

    refreshConnection: async (bridgeOverride) => {
      const bridge = bridgeOverride !== undefined ? bridgeOverride : getCopilotBridge();
      if (!bridge) {
        return;
      }
      const [appStatus, conn] = await Promise.all([
        bridge.getAppStatus(),
        bridge.getBackendConnection(),
      ]);
      set({ appStatus });
      connectClientsIfReady(conn);
    },

    restartBackend: async (bridgeOverride) => {
      const bridge = bridgeOverride !== undefined ? bridgeOverride : getCopilotBridge();
      if (!bridge) {
        return;
      }
      const conn = await bridge.restartBackend();
      const appStatus = await bridge.getAppStatus();
      set({ appStatus });
      connectClientsIfReady(conn);
    },

    sendControl: (action, meetingTitleOrOptions) => {
      const wsClient = get().wsClient;
      if (!wsClient) {
        throw new Error('WebSocket 客户端尚未就绪');
      }
      const env = wsClient.sendControl(action, meetingTitleOrOptions);
      const detailTitle =
        typeof meetingTitleOrOptions === 'string'
          ? meetingTitleOrOptions.trim()
          : meetingTitleOrOptions?.meeting_title?.trim();
      set((state) => ({
        eventLog: appendLog(state.eventLog, {
          direction: 'out',
          type: env.type,
          ts_ms: env.ts_ms,
          seq: env.seq,
          summary: `发送控制指令: action=${action}${detailTitle ? ` (${detailTitle})` : ''}`,
          raw: env,
        }),
      }));
    },

    sendPing: () => {
      const wsClient = get().wsClient;
      if (!wsClient) {
        throw new Error('WebSocket 客户端尚未就绪');
      }
      const env = wsClient.sendPing();
      set((state) => ({
        eventLog: appendLog(state.eventLog, {
          direction: 'out',
          type: env.type,
          ts_ms: env.ts_ms,
          seq: env.seq,
          summary: '发送心跳 (ping)',
          raw: env,
        }),
      }));
    },

    clearEventLog: () => set({ eventLog: [] }),

    teardown: () => {
      const { wsClient, unsubscribeBridge } = get();
      wsClient?.disconnect();
      unsubscribeBridge?.();
      set({
        wsClient: null,
        apiClient: null,
        unsubscribeBridge: null,
        wsState: 'disconnected',
      });
    },
  };
});
