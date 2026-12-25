import { useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Loader2,
  RefreshCw,
  Wifi,
  XCircle,
} from 'lucide-react';
import { toast } from 'sonner';
import type { SystemProxyInfo } from '../../types/bridge';
import type { NetworkCheck, NetworkMode } from '../../types/contract';
import { getCopilotBridge } from '../../services/bridgeClient';
import { useConnectionStore } from '../../stores/connectionStore';
import { useSettingsStore } from '../../stores/settingsStore';
import { Badge, Button, Input, cn } from '../ui';
import {
  SETTINGS_SELECT_CLASS,
  SettingsGroup,
  SettingsNoticeStrip,
  SettingsPageHeader,
  SettingsRow,
  SettingsSurface,
} from './SettingsSectionLayout';

const NETWORK_MODES: ReadonlyArray<{
  value: NetworkMode;
  label: string;
  desc: string;
}> = [
  {
    value: 'auto',
    label: '自动推荐',
    desc: '优先直连，网络异常时自动回退系统代理（鉴权失败不重试）。',
  },
  {
    value: 'direct',
    label: '强制直连',
    desc: '直接连接服务商，忽略系统与环境变量代理。',
  },
  {
    value: 'system',
    label: '系统代理',
    desc: '使用操作系统代理设置，修改后需重启本地引擎生效。',
  },
  {
    value: 'custom',
    label: '自定义代理',
    desc: '使用下方填写的代理服务器，密码仅在本机加密保存。',
  },
];

const PROXY_PROTOCOLS = [
  { value: 'http', label: 'HTTP' },
  { value: 'https', label: 'HTTPS' },
  { value: 'socks5', label: 'SOCKS5' },
  { value: 'socks5h', label: 'SOCKS5H' },
] as const;

const SERVICE_LABELS: Record<string, string> = {
  llm: '解释大模型',
  embedding: '向量模型',
  asr: '语音识别',
};

const STAGE_LABELS: Record<string, string> = {
  dns: '域名解析',
  tcp: '连接建立',
  tls: '安全握手',
  https: '接口连通',
  http: '接口连通',
  ws: '实时通道',
};

function parseProxyEndpoint(raw: string): { protocol: string; host: string; port: string } {
  const fallback = { protocol: 'http', host: '', port: '' };
  if (!raw.trim()) {
    return fallback;
  }
  try {
    const parsed = new URL(raw);
    return {
      protocol: parsed.protocol.replace(':', ''),
      host: parsed.hostname,
      port: parsed.port,
    };
  } catch {
    return fallback;
  }
}

function composeProxyUrl(protocol: string, host: string, port: string): string {
  const cleanedHost = host.trim();
  if (!cleanedHost) {
    return '';
  }
  const hostPart =
    cleanedHost.includes(':') && !cleanedHost.startsWith('[')
      ? `[${cleanedHost}]`
      : cleanedHost;
  const cleanedPort = port.trim();
  return `${protocol}://${hostPart}${cleanedPort ? `:${cleanedPort}` : ''}`;
}

function CheckStatusDot({ check }: { check: NetworkCheck }) {
  return (
    <span
      className={cn(
        'h-[7px] w-[7px] shrink-0 rounded-full',
        check.status === 'ok'
          ? 'bg-status-success'
          : check.status === 'failed'
            ? 'bg-status-danger'
            : 'bg-ink-muted',
      )}
      aria-hidden="true"
    />
  );
}

export function NetworkSettingsPanel() {
  const bridge = getCopilotBridge();
  const apiClient = useConnectionStore((s) => s.apiClient);
  const restartBackend = useConnectionStore((s) => s.restartBackend);
  const {
    settings,
    dirty,
    saving,
    networkDiagnostics,
    networkDiagnosticsLoading,
    networkDiagnosticsError,
    updateNetwork,
    saveSecrets,
    clearSecret,
    runNetworkDiagnostics,
  } = useSettingsStore();

  const parsed = useMemo(
    () => parseProxyEndpoint(settings.network.proxy_url),
    [settings.network.proxy_url],
  );
  const [proxyProtocol, setProxyProtocol] = useState(parsed.protocol);
  const [proxyHost, setProxyHost] = useState(parsed.host);
  const [proxyPort, setProxyPort] = useState(parsed.port);
  const [proxyPasswordDraft, setProxyPasswordDraft] = useState('');
  const [savingProxyPassword, setSavingProxyPassword] = useState(false);
  const [clearingProxyPassword, setClearingProxyPassword] = useState(false);
  const [systemProxyInfo, setSystemProxyInfo] = useState<SystemProxyInfo | null>(null);
  const [resolvingSystemProxy, setResolvingSystemProxy] = useState(false);
  const [restartingEngine, setRestartingEngine] = useState(false);

  useEffect(() => {
    setProxyProtocol(parsed.protocol);
    setProxyHost(parsed.host);
    setProxyPort(parsed.port);
  }, [parsed.protocol, parsed.host, parsed.port]);

  const applyProxyEndpoint = (next: {
    protocol?: string;
    host?: string;
    port?: string;
  }) => {
    const protocol = next.protocol ?? proxyProtocol;
    const host = next.host ?? proxyHost;
    const port = next.port ?? proxyPort;
    setProxyProtocol(protocol);
    setProxyHost(host);
    setProxyPort(port);
    updateNetwork({ proxy_url: composeProxyUrl(protocol, host, port) });
  };

  const refreshSystemProxy = async () => {
    if (!bridge?.getSystemProxyInfo) {
      setSystemProxyInfo({
        state: 'unavailable',
        proxyUrl: null,
        raw: '',
        source: 'none',
        message: '当前预览环境无法读取系统代理设置',
      });
      return;
    }
    setResolvingSystemProxy(true);
    try {
      const info = await bridge.getSystemProxyInfo();
      setSystemProxyInfo(info);
    } catch (err) {
      setSystemProxyInfo({
        state: 'unavailable',
        proxyUrl: null,
        raw: '',
        source: 'none',
        message: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setResolvingSystemProxy(false);
    }
  };

  const handleSaveProxyPassword = async () => {
    if (!bridge) {
      toast.error('代理密码仅支持在桌面客户端中加密保存');
      return;
    }
    if (!proxyPasswordDraft.trim()) {
      toast.warning('请输入代理密码');
      return;
    }
    setSavingProxyPassword(true);
    try {
      const result = await saveSecrets(
        bridge,
        { proxy_password: proxyPasswordDraft },
        apiClient,
      );
      setProxyPasswordDraft('');
      toast.success(
        result.synced
          ? '代理密码已加密保存并同步到本地引擎'
          : '代理密码已加密保存，将在本地引擎就绪后同步',
      );
    } catch {
      // Error surfaced by store
    } finally {
      setSavingProxyPassword(false);
    }
  };

  const handleClearProxyPassword = async () => {
    if (!bridge) return;
    setClearingProxyPassword(true);
    try {
      await clearSecret(bridge, { scope: 'proxy' }, apiClient);
      toast.success('本机代理密码已清除');
    } catch {
      // Error surfaced by store
    } finally {
      setClearingProxyPassword(false);
    }
  };

  const handleRestartEngine = async () => {
    setRestartingEngine(true);
    try {
      await restartBackend();
      toast.success('本地引擎已重启，代理设置已按当前配置重新加载');
      void refreshSystemProxy();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setRestartingEngine(false);
    }
  };

  const handleDiagnose = async () => {
    if (!apiClient) {
      toast.error('本地引擎尚未就绪，无法执行网络诊断');
      return;
    }
    try {
      await runNetworkDiagnostics(apiClient, 5000);
    } catch {
      // Error surfaced by store
    }
  };

  const activeModeMeta =
    NETWORK_MODES.find((item) => item.value === settings.network.mode) ?? NETWORK_MODES[0];
  const needsSystemProxy =
    settings.network.mode === 'system' || settings.network.mode === 'auto';
  const customMissingUrl =
    settings.network.mode === 'custom' && !settings.network.proxy_url.trim();

  return (
    <div className="space-y-4" data-testid="settings-panel-network">
      <SettingsPageHeader
        title="网络"
        description="配置联网方式与代理，仅对本机生效且不随导出包迁移"
        actions={
          <Button
            variant="secondary"
            size="sm"
            data-testid="settings-network-diagnose-btn"
            disabled={!apiClient || networkDiagnosticsLoading}
            onClick={() => void handleDiagnose()}
          >
            {networkDiagnosticsLoading ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin text-brand" />
            ) : (
              <Activity className="h-3.5 w-3.5 text-ink-secondary" />
            )}
            <span>{networkDiagnosticsLoading ? '诊断中…' : '网络诊断'}</span>
          </Button>
        }
      />

      <SettingsSurface>
        {/* Group 1: 连接方式 */}
        <SettingsGroup title="连接方式">
          <div
            role="group"
            aria-label="网络连接方式"
            className="grid grid-cols-2 gap-1 rounded-[8px] bg-subtle p-[3px] sm:grid-cols-4"
          >
            {NETWORK_MODES.map((mode) => {
              const active = settings.network.mode === mode.value;
              return (
                <button
                  key={mode.value}
                  type="button"
                  data-testid={`settings-network-mode-${mode.value}`}
                  aria-pressed={active}
                  onClick={() => updateNetwork({ mode: mode.value })}
                  className={cn(
                    'flex h-[34px] items-center justify-center gap-2 rounded-[6px] px-3 text-[12.5px] leading-[18px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40',
                    active
                      ? 'bg-surface font-medium text-brand shadow-soft'
                      : 'font-normal text-ink-secondary hover:text-ink-primary',
                  )}
                >
                  <span
                    className={cn(
                      'inline-flex h-[12px] w-[12px] shrink-0 items-center justify-center rounded-full border-[1.5px]',
                      active ? 'border-brand' : 'border-border-soft bg-surface',
                    )}
                    aria-hidden="true"
                  >
                    {active ? (
                      <span className="h-[6px] w-[6px] rounded-full bg-brand" />
                    ) : null}
                  </span>
                  <span className="truncate">{mode.label}</span>
                </button>
              );
            })}
          </div>
          <p className="mt-2.5 text-[12px] leading-[18px] text-ink-secondary">
            {activeModeMeta.desc}
          </p>
        </SettingsGroup>

        {/* Group 2a: 系统代理检测（auto / system 模式） */}
        {needsSystemProxy ? (
          <SettingsGroup title="系统代理" contentClassName="mt-1">
            <SettingsRow
              label="检测当前系统代理"
              description="读取操作系统代理配置；若企业按域名分流，建议改用自定义代理。"
              control={
                <Button
                  variant="secondary"
                  size="sm"
                  data-testid="settings-network-refresh-system-proxy"
                  disabled={resolvingSystemProxy}
                  onClick={() => void refreshSystemProxy()}
                >
                  <RefreshCw
                    className={cn('h-3.5 w-3.5', resolvingSystemProxy && 'animate-spin')}
                  />
                  <span>{resolvingSystemProxy ? '检测中…' : '检测系统代理'}</span>
                </Button>
              }
            />
            {systemProxyInfo ? (
              <SettingsNoticeStrip
                className="mb-1"
                tone={
                  systemProxyInfo.state === 'proxy'
                    ? 'success'
                    : systemProxyInfo.state === 'direct'
                      ? 'info'
                      : 'danger'
                }
                icon={
                  systemProxyInfo.state === 'proxy' ? (
                    <CheckCircle2 className="h-3.5 w-3.5" />
                  ) : systemProxyInfo.state === 'direct' ? (
                    <Wifi className="h-3.5 w-3.5 text-ink-muted" />
                  ) : (
                    <XCircle className="h-3.5 w-3.5" />
                  )
                }
              >
                <span className="text-ink-primary">{systemProxyInfo.message}</span>
              </SettingsNoticeStrip>
            ) : null}
          </SettingsGroup>
        ) : null}

        {/* Group 2b: 自定义代理服务器（custom 模式） */}
        {settings.network.mode === 'custom' ? (
          <SettingsGroup title="代理服务器" contentClassName="mt-1">
            <div className="divide-y divide-hairline">
              <SettingsRow
                htmlFor="network-proxy-protocol"
                label="协议"
                description="支持常见 HTTP 与 SOCKS 代理协议。"
                control={
                  <select
                    id="network-proxy-protocol"
                    data-testid="settings-network-proxy-protocol"
                    value={proxyProtocol}
                    onChange={(e) => applyProxyEndpoint({ protocol: e.target.value })}
                    className={cn(SETTINGS_SELECT_CLASS, 'sm:w-[320px]')}
                  >
                    {PROXY_PROTOCOLS.map((item) => (
                      <option key={item.value} value={item.value}>
                        {item.label}
                      </option>
                    ))}
                  </select>
                }
              />

              <SettingsRow
                htmlFor="network-proxy-host"
                label="地址"
                description="填写代理服务器主机名或内网地址。"
                control={
                  <Input
                    id="network-proxy-host"
                    inputSize="sm"
                    data-testid="settings-network-proxy-host"
                    value={proxyHost}
                    onChange={(e) => applyProxyEndpoint({ host: e.target.value })}
                    placeholder="例如 proxy.company.local"
                    className="h-[34px] w-full sm:w-[320px]"
                  />
                }
              />

              <SettingsRow
                htmlFor="network-proxy-port"
                label="端口"
                description="代理服务监听端口号。"
                control={
                  <Input
                    id="network-proxy-port"
                    inputSize="sm"
                    data-testid="settings-network-proxy-port"
                    inputMode="numeric"
                    value={proxyPort}
                    onChange={(e) =>
                      applyProxyEndpoint({ port: e.target.value.replace(/[^\d]/g, '') })
                    }
                    placeholder="7890"
                    className="tabular-nums-strict h-[34px] w-full sm:w-[320px]"
                  />
                }
              />

              <SettingsRow
                htmlFor="network-proxy-username"
                label="用户名"
                description="可选，仅在代理需要认证时填写。"
                control={
                  <Input
                    id="network-proxy-username"
                    inputSize="sm"
                    data-testid="settings-network-proxy-username"
                    value={settings.network.proxy_username}
                    onChange={(e) => updateNetwork({ proxy_username: e.target.value })}
                    placeholder="可选"
                    autoComplete="off"
                    className="h-[34px] w-full sm:w-[320px]"
                  />
                }
              />

              <SettingsRow
                htmlFor="network-proxy-password"
                label="密码"
                description={
                  <span className="inline-flex flex-wrap items-center gap-2">
                    <span>
                      {settings.network.has_proxy_password
                        ? '已加密保存，留空表示不修改。'
                        : '可选，仅在本机加密保存。'}
                    </span>
                    {settings.network.has_proxy_password ? (
                      <button
                        type="button"
                        data-testid="settings-network-clear-proxy-password"
                        className="font-medium text-status-danger hover:underline disabled:opacity-50"
                        disabled={clearingProxyPassword}
                        onClick={() => void handleClearProxyPassword()}
                      >
                        清除密码
                      </button>
                    ) : null}
                  </span>
                }
                control={
                  <div className="flex w-full items-center gap-2 sm:w-[320px]">
                    <Input
                      id="network-proxy-password"
                      inputSize="sm"
                      data-testid="settings-network-proxy-password"
                      type="password"
                      autoComplete="new-password"
                      value={proxyPasswordDraft}
                      onChange={(e) => setProxyPasswordDraft(e.target.value)}
                      placeholder={
                        settings.network.has_proxy_password ? '留空不修改' : '可选'
                      }
                      className="h-[34px] min-w-0 flex-1"
                    />
                    <Button
                      variant="secondary"
                      size="sm"
                      data-testid="settings-network-save-proxy-password"
                      disabled={savingProxyPassword || !bridge}
                      onClick={() => void handleSaveProxyPassword()}
                    >
                      {savingProxyPassword ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : null}
                      <span>保存</span>
                    </Button>
                  </div>
                }
              />
            </div>

            {customMissingUrl ? (
              <SettingsNoticeStrip
                tone="warning"
                className="mt-2"
                icon={<AlertTriangle className="h-3.5 w-3.5" />}
              >
                <span className="text-ink-primary">
                  请填写协议、代理地址与端口后再进行网络检测。
                </span>
              </SettingsNoticeStrip>
            ) : null}
          </SettingsGroup>
        ) : null}

        {/* Group 3: 直连例外 */}
        <SettingsGroup title="直连例外" contentClassName="mt-1">
          <SettingsRow
            htmlFor="network-no-proxy"
            label="直连地址列表"
            description="本地回环地址始终直连；支持域名后缀与内网网段，以逗号分隔。"
            control={
              <Input
                id="network-no-proxy"
                inputSize="sm"
                data-testid="settings-network-no-proxy"
                value={settings.network.no_proxy}
                onChange={(e) => updateNetwork({ no_proxy: e.target.value })}
                placeholder="例如 .company.internal"
                className="h-[34px] w-full sm:w-[320px]"
              />
            }
          />
        </SettingsGroup>

        {/* Group 4: 诊断结果（仅在发起诊断或出错后显示，合并为单组无重复） */}
        {networkDiagnosticsError || networkDiagnostics ? (
          <SettingsGroup
            title="连通性诊断结果"
            description={
              networkDiagnostics
                ? networkDiagnostics.proxy.configured
                  ? `当前路径：${networkDiagnostics.proxy.source} ${networkDiagnostics.proxy.url}`
                  : '当前路径：未使用代理（直连）'
                : undefined
            }
            badge={
              networkDiagnostics ? (
                <Badge
                  variant={networkDiagnostics.ok ? 'success' : 'danger'}
                  size="sm"
                  shape="pill"
                >
                  {networkDiagnostics.ok ? '核心链路可达' : '存在失败项'}
                </Badge>
              ) : undefined
            }
          >
            {networkDiagnosticsError ? (
              <SettingsNoticeStrip
                tone="danger"
                role="alert"
                icon={<XCircle className="h-3.5 w-3.5" />}
                className="mb-2"
              >
                <span className="text-ink-primary">{networkDiagnosticsError}</span>
              </SettingsNoticeStrip>
            ) : null}

            {networkDiagnostics ? (
              <div
                className="divide-y divide-hairline"
                data-testid="settings-network-diagnostics-list"
              >
                {networkDiagnostics.checks.map((check) => (
                  <div key={check.id} className="py-3 text-[12px] leading-[18px]">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 font-medium text-ink-primary">
                        <CheckStatusDot check={check} />
                        <span>
                          {SERVICE_LABELS[check.service] ?? check.service} ·{' '}
                          {STAGE_LABELS[check.stage] ?? check.stage}
                        </span>
                        <span className="text-[11.5px] font-normal text-ink-muted">
                          {check.via === 'proxy'
                            ? '经代理'
                            : check.via === 'direct'
                              ? '直连'
                              : '未发起'}
                        </span>
                      </div>
                      <span className="tabular-nums-strict text-[11.5px] text-ink-secondary">
                        {check.latency_ms} ms
                        {check.code ? (
                          <span className="ml-2 font-mono text-[11px] text-status-danger">
                            {check.code}
                          </span>
                        ) : null}
                      </span>
                    </div>
                    <p className="mt-1 pl-[15px] text-ink-secondary">{check.message}</p>
                    {check.advice ? (
                      <p className="mt-0.5 pl-[15px] text-[11.5px] text-ink-muted">
                        建议：{check.advice}
                      </p>
                    ) : null}
                  </div>
                ))}
              </div>
            ) : null}
          </SettingsGroup>
        ) : null}

        {/* Surface Footer: 保存状态 + 重启引擎 */}
        <div className="flex flex-wrap items-center justify-between gap-3 bg-subtle/40 px-6 py-3.5">
          <span className="text-[12px] text-ink-secondary">
            仅本机生效，不随配置导出 ·{' '}
            {saving ? '正在保存…' : dirty ? '待自动保存' : '已保存'}
          </span>
          <Button
            variant="secondary"
            size="sm"
            data-testid="settings-network-restart-engine"
            disabled={restartingEngine}
            onClick={() => void handleRestartEngine()}
          >
            <RefreshCw
              className={cn('h-3.5 w-3.5', restartingEngine && 'animate-spin')}
            />
            <span>{restartingEngine ? '重启中…' : '重启引擎生效'}</span>
          </Button>
        </div>
      </SettingsSurface>
    </div>
  );
}
