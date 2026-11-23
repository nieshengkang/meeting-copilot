import { Activity, RefreshCw, Server, Wifi, WifiOff } from 'lucide-react';
import { useConnectionStore } from '../stores/connectionStore';
import { useMeetingStore } from '../stores/meetingStore';
import { isAnyMockActive, useSettingsStore } from '../stores/settingsStore';
import { MockModeBadge } from './MockModeBadge';

const WS_STATE_META: Record<
  string,
  { label: string; colorClass: string }
> = {
  connected: { label: 'WS 已连接', colorClass: 'text-emerald-700 bg-emerald-50 border-emerald-200' },
  connecting: { label: 'WS 连接中', colorClass: 'text-sky-700 bg-sky-50 border-sky-200' },
  reconnecting: { label: 'WS 重连中', colorClass: 'text-amber-700 bg-amber-50 border-amber-200' },
  auth_failed: { label: 'WS 鉴权失败 (4401)', colorClass: 'text-rose-700 bg-rose-50 border-rose-200' },
  disconnected: { label: 'WS 未连接', colorClass: 'text-slate-600 bg-slate-100 border-slate-200' },
};

const BACKEND_STATE_META: Record<
  string,
  { label: string; dotClass: string; badgeClass: string }
> = {
  ready: {
    label: '后端在线',
    dotClass: 'bg-emerald-500',
    badgeClass: 'border-emerald-200 bg-emerald-50 text-emerald-800',
  },
  starting: {
    label: '后端启动中',
    dotClass: 'bg-sky-500 animate-pulse',
    badgeClass: 'border-sky-200 bg-sky-50 text-sky-800',
  },
  error: {
    label: '后端异常',
    dotClass: 'bg-rose-500',
    badgeClass: 'border-rose-200 bg-rose-50 text-rose-800',
  },
  stopped: {
    label: '后端未启动',
    dotClass: 'bg-slate-400',
    badgeClass: 'border-slate-200 bg-slate-100 text-slate-700',
  },
};

export function TopStatusBar() {
  const {
    bridgeAvailable,
    connection,
    appStatus,
    wsState,
    serverStatus,
    heartbeatLatencyMs,
    restartBackend,
    refreshConnection,
  } = useConnectionStore();

  const settings = useSettingsStore((s) => s.settings);
  const connectivityResults = useSettingsStore((s) => s.connectivityResults);
  const meetingIsMock = useMeetingStore((s) => s.isMock);
  const mockActive =
    isAnyMockActive(settings, connectivityResults) || meetingIsMock;

  const backendState = connection?.state ?? appStatus?.backendState ?? 'stopped';
  const backendMeta = BACKEND_STATE_META[backendState] ?? BACKEND_STATE_META.stopped;
  const wsMeta = WS_STATE_META[wsState] ?? WS_STATE_META.disconnected;

  const handleRestart = async () => {
    try {
      await restartBackend();
    } catch {
      await refreshConnection();
    }
  };

  return (
    <header className="flex h-14 shrink-0 items-center justify-between border-b border-slate-200 bg-white px-5">
      <div className="flex flex-wrap items-center gap-2.5">
        <span
          className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium ${backendMeta.badgeClass}`}
          title={connection?.baseUrl ? `本地地址：${connection.baseUrl}` : undefined}
        >
          <span className={`h-2 w-2 rounded-full ${backendMeta.dotClass}`} />
          <Server className="h-3.5 w-3.5" />
          <span>{backendMeta.label}</span>
          {connection?.version ? (
            <span className="text-[11px] opacity-75">v{connection.version}</span>
          ) : null}
          {connection?.mode === 'external' ? (
            <span className="rounded bg-white/70 px-1.5 py-0.2 text-[10px] font-semibold">
              外部后端
            </span>
          ) : null}
        </span>

        <span
          className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium ${wsMeta.colorClass}`}
        >
          {wsState === 'connected' ? (
            <Wifi className="h-3.5 w-3.5" />
          ) : (
            <WifiOff className="h-3.5 w-3.5" />
          )}
          <span>{wsMeta.label}</span>
          {wsState === 'connected' && heartbeatLatencyMs !== null ? (
            <span className="text-[11px] opacity-75">({heartbeatLatencyMs}ms)</span>
          ) : null}
        </span>

        {serverStatus ? (
          <span className="inline-flex items-center gap-1.5 rounded-full border border-indigo-200 bg-indigo-50 px-3 py-1 text-xs font-medium text-indigo-800">
            <Activity className="h-3.5 w-3.5" />
            <span>会议状态：{serverStatus.state}</span>
          </span>
        ) : null}
      </div>

      <div className="flex items-center gap-2.5">
        {mockActive ? (
          <MockModeBadge compact />
        ) : (
          <span className="inline-flex items-center rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-800">
            真实配置模式
          </span>
        )}

        {!bridgeAvailable ? (
          <span className="rounded-md border border-slate-200 bg-slate-100 px-2.5 py-1 text-xs text-slate-600">
            浏览器预览模式（无 Electron Bridge）
          </span>
        ) : backendState === 'error' || backendState === 'stopped' ? (
          <button
            type="button"
            onClick={() => void handleRestart()}
            className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>重启后端</span>
          </button>
        ) : null}
      </div>
    </header>
  );
}
