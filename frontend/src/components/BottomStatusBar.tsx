import { useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  FlaskConical,
  RefreshCw,
  Server,
  Wifi,
  WifiOff,
} from 'lucide-react';
import { toast } from 'sonner';
import iconLock from '../assets/figma/icon-lock.svg';
import statusDot from '../assets/figma/status-dot.svg';
import {
  resolveActiveRuntimeProfile,
  useConnectionStore,
} from '../stores/connectionStore';
import { useKbStore } from '../stores/kbStore';
import { useMeetingStore } from '../stores/meetingStore';
import { classifyMockStatus, useSettingsStore } from '../stores/settingsStore';
import type { NavTab } from './Sidebar';
import {
  Badge,
  Button,
  Popover,
  PopoverContent,
  PopoverTrigger,
  cn,
} from './ui';

export interface BottomStatusBarProps {
  activeTab?: NavTab;
  onSelectTab?: (tab: NavTab) => void;
  hotwordCount?: number | null;
  /** Wave 15 (Screen O1): First-launch welcome bottom bar parity */
  welcomeMode?: boolean;
  modelsConfigured?: boolean;
}

const WS_DIAGNOSTIC_LABELS: Record<string, string> = {
  connected: '已连接',
  connecting: '连接中',
  reconnecting: '重连中',
  auth_failed: '鉴权失败 (4401)',
  disconnected: '未连接',
};

function formatAsrLabel(provider: string, engine: string, isProd = false): string {
  if (provider === 'mock') {
    return isProd ? '未配置' : '演示识别';
  }
  if (provider === 'volcengine') {
    if (engine === 'seedasr_twopass') {
      return '豆包实时精修';
    }
    if (engine === 'seedasr_streaming') {
      return '豆包纯流式';
    }
    if (engine === 'bigmodel_twopass') {
      return '豆包 1.0 精修';
    }
    return engine ? `火山豆包 (${engine})` : '火山豆包 ASR';
  }
  if (provider === 'dashscope' || provider === 'aliyun') {
    if (engine === 'qwen3-asr-flash-realtime') {
      return '千问实时 ASR';
    }
    return engine ? `阿里云 ${engine}` : '阿里云百炼 ASR';
  }
  if (provider === 'tencent') {
    return engine ? `腾讯云 ${engine}` : '腾讯云 ASR';
  }
  return engine ? `${provider} (${engine})` : provider;
}

export function BottomStatusBar({
  activeTab = 'meeting',
  onSelectTab,
  hotwordCount,
  welcomeMode = false,
  modelsConfigured = false,
}: BottomStatusBarProps) {
  const [restarting, setRestarting] = useState(false);

  const kbs = useKbStore((s) => s.kbs);

  const bridgeAvailable = useConnectionStore((s) => s.bridgeAvailable);
  const connection = useConnectionStore((s) => s.connection);
  const appStatus = useConnectionStore((s) => s.appStatus);
  const serverStatus = useConnectionStore((s) => s.serverStatus);
  const wsState = useConnectionStore((s) => s.wsState);
  const heartbeatLatencyMs = useConnectionStore((s) => s.heartbeatLatencyMs);
  const lastWsError = useConnectionStore((s) => s.lastWsError);
  const restartBackend = useConnectionStore((s) => s.restartBackend);
  const refreshConnection = useConnectionStore((s) => s.refreshConnection);

  const settings = useSettingsStore((s) => s.settings);
  const connectivityResults = useSettingsStore((s) => s.connectivityResults);
  const meetingId = useMeetingStore((s) => s.meetingId);
  const meetingState = useMeetingStore((s) => s.meetingState);
  const meetingSourceMode = useMeetingStore((s) => s.sourceMode);
  const meetingIsMock = useMeetingStore((s) => s.isMock);
  const runtimeProfile = resolveActiveRuntimeProfile(
    serverStatus,
    appStatus,
    connection,
  );
  const isProd = runtimeProfile === 'production';
  const mockStatus = classifyMockStatus({
    settings,
    connectivityResults,
    meetingId,
    meetingState,
    meetingSourceMode,
    meetingIsMock,
    runtimeProfile,
  });

  const backendState = connection?.state ?? appStatus?.backendState ?? 'stopped';

  const statusMeta =
    backendState === 'ready'
      ? {
          label: '本地引擎就绪',
          badgeLabel: '就绪',
          badgeVariant: 'success' as const,
          dotClass: 'bg-status-success',
          isReady: true,
        }
      : backendState === 'starting'
        ? {
            label: '正在启动引擎',
            badgeLabel: '启动中',
            badgeVariant: 'brand' as const,
            dotClass: 'bg-brand animate-pulse',
            isReady: false,
          }
        : {
            label: '本地引擎离线',
            badgeLabel: backendState === 'error' ? '异常' : '离线',
            badgeVariant:
              backendState === 'error'
                ? ('danger' as const)
                : ('default' as const),
            dotClass:
              backendState === 'error' ? 'bg-status-danger' : 'bg-ink-muted',
            isReady: false,
          };

  const primaryLlm = settings.llm.profiles.find(
    (p) => p.id === settings.llm.primary_profile_id,
  );
  const asrDisplay = formatAsrLabel(settings.asr.provider, settings.asr.engine, isProd);
  const llmDisplay =
    primaryLlm?.provider === 'mock'
      ? isProd
        ? '未配置'
        : '演示模型'
      : primaryLlm?.name || primaryLlm?.model || '未配置';

  const modeLabel = !bridgeAvailable
    ? '浏览器预览（无桌面桥接）'
    : connection?.mode === 'external' || appStatus?.mode === 'external'
      ? `外部服务 · ${isProd ? '生产态' : '开发态'}`
      : `本地托管 · ${isProd ? '生产态' : '开发态'}`;

  const diagnosticError =
    connection?.error ?? appStatus?.error ?? lastWsError?.message ?? null;

  const encryptionUnavailable = appStatus?.encryptionAvailable === false;

  const handleRefreshConnection = () => {
    void refreshConnection().catch((err: unknown) => {
      const message = err instanceof Error ? err.message : '刷新连接状态失败';
      toast.error(`刷新状态失败：${message}`);
    });
  };

  const handleRestart = async () => {
    setRestarting(true);
    try {
      await restartBackend();
      toast.success('本地引擎已重新启动');
    } catch (err) {
      await refreshConnection().catch(() => undefined);
      const message = err instanceof Error ? err.message : '重启失败，请稍后重试';
      toast.error(`重启本地引擎失败：${message}`);
    } finally {
      setRestarting(false);
    }
  };

  const totalKbDocs = kbs.reduce((acc, k) => acc + (k.doc_count || 0), 0);
  const welcomeLeftLabel =
    backendState === 'ready'
      ? `本地核心已连接 (127.0.0.1) · ${modelsConfigured ? '实时链路已就绪' : '实时链路待配置模型'}`
      : statusMeta.label;

  return (
    <footer
      data-testid="bottom-status-bar"
      className={cn(
        'flex h-[27px] shrink-0 items-center justify-between gap-4 border-t border-hairline text-[11px] leading-[16px] text-ink-secondary select-none',
        welcomeMode ? 'bg-surface px-[16px]' : 'bg-canvas px-[18px] text-[11.5px]',
      )}
    >
      {/* Left: Engine status dot & diagnostic Popover */}
      <div className="flex min-w-0 items-center gap-[6px]">
        <Popover>
          <PopoverTrigger asChild>
            <button
              type="button"
              data-testid="engine-diagnostic-trigger"
              className={cn(
                'inline-flex h-[20px] items-center gap-[6px] rounded px-1 font-medium leading-[16px] transition-colors hover:bg-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35',
                welcomeMode
                  ? cn(
                      'text-[11px]',
                      statusMeta.isReady ? 'text-status-success' : 'text-ink-primary',
                    )
                  : 'text-[11.5px] text-ink-primary',
              )}
            >
              {statusMeta.isReady ? (
                <span className="inline-flex h-[7px] w-[7px] shrink-0 items-center justify-center">
                  <img src={statusDot} alt="" width={7} height={7} />
                </span>
              ) : (
                <span
                  className={cn('h-[7px] w-[7px] shrink-0 rounded-full', statusMeta.dotClass)}
                />
              )}
              <span className="truncate whitespace-nowrap">
                {welcomeMode ? welcomeLeftLabel : statusMeta.label}
              </span>
            </button>
          </PopoverTrigger>

          <PopoverContent
            data-testid="engine-diagnostic-popover"
            side="top"
            align="start"
            sideOffset={8}
            className="w-80 p-4"
          >
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Server className="h-4 w-4 text-brand" />
                <h3 className="text-sm font-semibold text-ink-primary">
                  系统健康与连接诊断
                </h3>
              </div>
              <Badge variant={statusMeta.badgeVariant} size="sm" shape="pill">
                {statusMeta.badgeLabel}
              </Badge>
            </div>

            <dl className="mt-3 space-y-2 border-t border-hairline pt-3 text-xs">
              <div className="flex items-center justify-between gap-3">
                <dt className="text-ink-muted">服务地址</dt>
                <dd className="truncate font-mono text-[11px] text-ink-primary">
                  {connection?.baseUrl ?? '未连接'}
                </dd>
              </div>
              <div className="flex items-center justify-between gap-3">
                <dt className="text-ink-muted">引擎版本</dt>
                <dd className="tabular-nums-strict font-mono text-[11px] text-ink-primary">
                  {connection?.version ?? appStatus?.version
                    ? `v${connection?.version ?? appStatus?.version}`
                    : '—'}
                </dd>
              </div>
              <div className="flex items-center justify-between gap-3">
                <dt className="text-ink-muted">WebSocket 通道</dt>
                <dd className="inline-flex items-center gap-1 text-ink-primary">
                  {wsState === 'connected' ? (
                    <Wifi className="h-3.5 w-3.5 text-status-success" />
                  ) : (
                    <WifiOff className="h-3.5 w-3.5 text-ink-muted" />
                  )}
                  <span>{WS_DIAGNOSTIC_LABELS[wsState] ?? wsState}</span>
                </dd>
              </div>
              <div className="flex items-center justify-between gap-3">
                <dt className="text-ink-muted">心跳延迟</dt>
                <dd className="tabular-nums-strict font-mono text-[11px] text-ink-primary">
                  {heartbeatLatencyMs !== null ? `${heartbeatLatencyMs} ms` : '—'}
                </dd>
              </div>
              <div className="flex items-center justify-between gap-3">
                <dt className="text-ink-muted">运行模式</dt>
                <dd className="text-ink-primary">{modeLabel}</dd>
              </div>
            </dl>

            {diagnosticError ? (
              <div className="mt-3 flex items-start gap-2 rounded-lg border border-status-danger/25 bg-status-danger/10 px-2.5 py-2 text-[11px] text-rose-700 dark:text-rose-300">
                <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span className="break-all">{diagnosticError}</span>
              </div>
            ) : null}

            <div className="mt-3.5 flex items-center justify-end gap-2 border-t border-hairline pt-3">
              <Button
                variant="ghost"
                size="xs"
                onClick={handleRefreshConnection}
                disabled={!bridgeAvailable || restarting}
              >
                刷新状态
              </Button>
              <Button
                data-testid="diagnostic-restart-btn"
                variant="secondary"
                size="xs"
                onClick={() => void handleRestart()}
                disabled={!bridgeAvailable || restarting}
              >
                <RefreshCw
                  className={cn('h-3.5 w-3.5', restarting && 'animate-spin')}
                />
                <span>{restarting ? '正在重启...' : '重启本地引擎'}</span>
              </Button>
            </div>
          </PopoverContent>
        </Popover>
      </div>

      {/* Middle: Contextual page status summary (1:1 Figma Screens A / C / D / E / L; hidden in Screen O1 welcomeMode) */}
      {!welcomeMode
        ? (() => {
            const kbCount = kbs.length;
            const totalDocs = totalKbDocs;
            const totalChunks = kbs.reduce((acc, k) => acc + (k.chunk_count || 0), 0);
            const hotwordSuffix = settings.asr.hotwords_enabled
              ? typeof hotwordCount === 'number' && hotwordCount > 0
                ? ` · 热词 ${hotwordCount} 条`
                : ' · 动态热词'
              : '';
            const centerText =
              activeTab === 'knowledge'
                ? kbCount > 0
                  ? `知识库混合检索已就绪 · ${kbCount} 个库 · ${totalDocs} 篇文档 · ${totalChunks} 切片`
                  : '知识库混合检索已就绪 · 支持 7 类办公文档与 LanceDB + BM25 混合召回'
                : activeTab === 'history'
                  ? '历史会议与纪要均仅保存在本机 SQLite 数据库 · 支持一键导出 Markdown'
                  : activeTab === 'settings'
                    ? `${isProd ? '生产模式' : '开发模式'} · ${asrDisplay} + ${llmDisplay}${hotwordSuffix}`
                    : activeTab === 'usage'
                      ? '费用为本机按官方公开单价估算，最终以各云厂商控制台账单为准'
                      : `识别：${asrDisplay} · 解释：${llmDisplay}${hotwordSuffix}`;
            return (
              <div
                data-testid="bottom-model-summary"
                className="hidden min-w-0 truncate text-[11.5px] font-normal leading-[16px] text-ink-secondary md:block"
                title={centerText}
              >
                {centerText}
              </div>
            );
          })()
        : null}

      {/* Right: Screen O1 welcome summary OR Encryption indicator & honest demo-mode shortcut */}
      {welcomeMode ? (
        <div
          data-testid="bottom-welcome-summary"
          className="shrink-0 truncate text-[11px] font-normal leading-[16px] text-ink-muted"
        >
          知识库 {totalKbDocs} 篇 · 热词 {typeof hotwordCount === 'number' ? hotwordCount : 0} 个 · 首次引导态 · F1 帮助中心
        </div>
      ) : (
        <div className="flex shrink-0 items-center gap-3">
          {encryptionUnavailable ? (
            <span
              data-testid="bottom-encryption-status"
              className="inline-flex items-center gap-[5px] text-[11.5px] font-medium text-amber-700 dark:text-amber-300"
              title="当前本机系统加密服务不可用，请检查操作系统安全存储状态"
            >
              <AlertTriangle className="h-3 w-3 text-status-warning" />
              <span>系统加密不可用</span>
            </span>
          ) : (
            <span
              data-testid="bottom-encryption-status"
              className="inline-flex items-center gap-[5px] text-[11.5px] font-normal leading-[16px] text-ink-secondary"
              title="密钥由本机系统加密保护，不上传、不明文保存"
            >
              <span className="inline-flex h-[12px] w-[12px] shrink-0 items-center justify-center">
                <img
                  src={iconLock}
                  alt=""
                  width={12}
                  height={12}
                  className="dark:brightness-125"
                />
              </span>
              <span className="whitespace-nowrap">本机加密存储</span>
            </span>
          )}

          {mockStatus.kind !== 'none' ? (
            <button
              type="button"
              data-testid="bottom-mock-badge"
              data-mock-kind={mockStatus.kind}
              onClick={() => onSelectTab?.('settings')}
              title={mockStatus.title}
              className="inline-flex h-4 items-center gap-1 rounded px-1.5 text-[11px] font-medium text-amber-700 transition-colors hover:bg-status-warning/15 dark:text-amber-300"
            >
              <FlaskConical className="h-3 w-3 text-status-warning" />
              <span>{mockStatus.label}</span>
            </button>
          ) : null}
        </div>
      )}
    </footer>
  );
}
