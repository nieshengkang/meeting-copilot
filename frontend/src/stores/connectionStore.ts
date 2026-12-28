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
  WsErrorPayload,
  WsSpeakerUpdatedPayload,
  WsStatusPayload,
  WsTranscriptFinalPayload,
  WsUtteranceSpeakerUpdatedPayload,
} from '../types/contract';
import { useMeetingStore } from './meetingStore';
import { safeRagMessage } from './meetingStoreHelpers';

/** Wave 28 passive tap hooks — never alter WS order, never throw into WS callbacks. */
export interface WatchConnectionTap {
  onConnectionStateChange?: (wsState: WsConnectionState) => void;
  onConnectionOpened?: (connectionGeneration: number) => void;
  onStatus?: (payload: WsStatusPayload) => void;
  onTranscriptFinal?: (payload: WsTranscriptFinalPayload) => void;
  onUtteranceSpeakerUpdated?: (payload: WsUtteranceSpeakerUpdatedPayload) => void;
  onSpeakerUpdated?: (payload: WsSpeakerUpdatedPayload) => void;
  onMessageMeta?: (meta: { seq: number; type: string }) => void;
  onControlSent?: (action: ControlAction, connectionGeneration: number) => void;
}

let activeWatchTap: WatchConnectionTap | null = null;

export function registerWatchTap(tap: WatchConnectionTap): () => void {
  activeWatchTap = tap;
  return () => {
    if (activeWatchTap === tap) {
      activeWatchTap = null;
    }
  };
}

export function unregisterWatchTap(tap?: WatchConnectionTap): void {
  if (!tap || activeWatchTap === tap) {
    activeWatchTap = null;
  }
}

function notifyWatchTap(fn: (tap: WatchConnectionTap) => void): void {
  const tap = activeWatchTap;
  if (!tap) return;
  try {
    fn(tap);
  } catch {
    // Watch errors must never bubble into WebSocket or meeting lifecycle callbacks.
  }
}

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

// Event diagnostics are metadata only. Never retain a server-supplied event name or payload.
const LOG_EVENT_TYPES = new Set([
  'status', 'transcript.partial', 'transcript.final', 'segment.created',
  'explain.delta', 'explain.done', 'ask.delta', 'ask.done', 'error', 'pong',
  'utterance.speaker_updated', 'speaker.updated',
]);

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
          if (wsState === 'disconnected' || wsState === 'reconnecting') {
            useMeetingStore.getState().handleConnectionLost();
          }
          notifyWatchTap((tap) => tap.onConnectionStateChange?.(wsState));
        },
        onConnectionOpened: () => {
          // M21-FE-004: 每次成功 onopen 建立连接代次（跨 LocalCoreWsClient 重建也单调）。
          const nextGeneration = get().connectionGeneration + 1;
          set({ connectionGeneration: nextGeneration });
          useMeetingStore.getState().handleConnectionOpened(nextGeneration);
          notifyWatchTap((tap) => tap.onConnectionOpened?.(nextGeneration));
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
          notifyWatchTap((tap) => tap.onStatus?.(payload));
        },
        onTranscriptPartial: (payload) => {
          useMeetingStore.getState().handleTranscriptPartial(payload);
        },
        onTranscriptFinal: (payload) => {
          useMeetingStore.getState().handleTranscriptFinal(payload);
          notifyWatchTap((tap) => tap.onTranscriptFinal?.(payload));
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
          notifyWatchTap((tap) => tap.onUtteranceSpeakerUpdated?.(payload));
        },
        onSpeakerUpdated: (payload) => {
          useMeetingStore.getState().handleSpeakerUpdated(payload);
          notifyWatchTap((tap) => tap.onSpeakerUpdated?.(payload));
        },
        onPong: (latencyMs) => {
          set({ heartbeatLatencyMs: latencyMs });
        },
        onServerError: (payload) => {
          if (payload.code === 'NO_UTTERANCE_TO_EXPLAIN') {
            useMeetingStore.getState().handleWsError({
              code: payload.code, meeting_id: payload.meeting_id, message: '暂无新内容可解释',
            });
            return;
          }
          if (payload.ask_id || payload.segment_id || payload.source === 'kb_search') {
            // The meeting store handles scoped failures. Never surface them as global errors.
            useMeetingStore.getState().handleWsError({
              meeting_id: payload.meeting_id,
              segment_id: payload.segment_id,
              ask_id: payload.ask_id,
              attempt: payload.attempt,
              code: /^(?:KB_REINDEX_REQUIRED|KB_NOT_FOUND|EXPLAIN_TIMEOUT|PROVIDER_(?:TIMEOUT|AUTH_FAILED|NOT_CONFIGURED|UNREACHABLE)|NETWORK_(?:DNS|PROXY|TLS)_FAILED)$/.test(payload.code)
                ? payload.code : 'INTERNAL_ERROR',
              message: safeRagMessage(payload.message, payload.code) ?? '模型请求失败，请稍后重试。',
            });
            return;
          }
          set({ lastWsError: payload });
          useMeetingStore.getState().handleWsError(payload);
        },
        onMessage: (envelope) => {
          set((state) => ({
            eventLog: appendLog(state.eventLog, {
              direction: 'in',
              type: LOG_EVENT_TYPES.has(envelope.type) ? envelope.type : 'unknown',
              ts_ms: envelope.ts_ms,
              seq: envelope.seq,
            }),
          }));
          notifyWatchTap((tap) => tap.onMessageMeta?.({ seq: envelope.seq, type: envelope.type }));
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
      set((state) => ({
        eventLog: appendLog(state.eventLog, {
          direction: 'out',
          type: env.type,
          ts_ms: env.ts_ms,
          seq: env.seq,
        }),
      }));
      notifyWatchTap((tap) => tap.onControlSent?.(action, get().connectionGeneration));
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
