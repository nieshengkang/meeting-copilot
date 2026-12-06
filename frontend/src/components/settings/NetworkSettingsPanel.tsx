import { useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Loader2,
  Lock,
  PlugZap,
  RefreshCw,
  ShieldCheck,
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

const NETWORK_MODES: ReadonlyArray<{
  value: NetworkMode;
  label: string;
  desc: string;
}> = [
  {
    value: 'auto',
    label: '自动（推荐）',
    desc: '先直连；仅 DNS、TCP/TLS 网络失败时回退到 Windows 系统代理。401/403 不重试。',
  },
  {
    value: 'direct',
    label: '强制直连',
    desc: '忽略所有环境代理变量，直接连接服务商。适合公司网络不限制出站的电脑。',
  },
  {
    value: 'system',
    label: '系统代理',
    desc: '使用 Electron 解析的 Windows 系统代理/PAC。系统代理不可用时会明确报错。',
  },
  {
    value: 'custom',
    label: '自定义代理',
    desc: '使用本机填写的 HTTP/HTTPS/SOCKS 代理；代理密码由本机系统加密保存。',
  },
];

const PROXY_PROTOCOLS = [
  { value: 'http', label: 'HTTP' },
  { value: 'https', label: 'HTTPS' },
  { value: 'socks5', label: 'SOCKS5' },
  { value: 'socks5h', label: 'SOCKS5H' },
] as const;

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

function checkStatusTone(check: NetworkCheck): string {
  if (check.status === 'ok') {
    return 'border-status-success/25 bg-status-success/10 text-emerald-800 dark:text-emerald-200';
  }
  if (check.status === 'failed') {
    return 'border-status-danger/25 bg-status-danger/10 text-rose-800 dark:text-rose-200';
  }
  return 'border-hairline bg-subtle/50 text-ink-secondary';
}

function CheckStatusIcon({ check }: { check: NetworkCheck }) {
  if (check.status === 'ok') {
    return <CheckCircle2 className="h-4 w-4 text-status-success" />;
  }
  if (check.status === 'failed') {
    return <XCircle className="h-4 w-4 text-status-danger" />;
  }
  return <AlertTriangle className="h-4 w-4 text-ink-muted" />;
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
        message: '当前预览环境无法访问 Electron 系统代理解析接口',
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
          ? '代理密码已加密保存并同步到本地引擎内存'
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
      toast.success('本地引擎已重启；Windows 系统代理将按当前设置重新解析');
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

  const needsSystemProxy = settings.network.mode === 'system' || settings.network.mode === 'auto';
  const customMissingUrl =
    settings.network.mode === 'custom' && !settings.network.proxy_url.trim();

  return (
    <div className="space-y-[18px]" data-testid="settings-panel-network">
      <section className="rounded-[12px] border border-hairline bg-surface px-[24px] py-[22px] shadow-card">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-[10px]">
            <h2 className="text-[15.5px] font-bold leading-[22px] text-ink-primary">
              跨电脑网络策略（仅本机生效）
            </h2>
            <span className="rounded-[5px] bg-subtle px-[8px] py-[2px] text-[11px] font-medium leading-[16px] text-ink-secondary">
              不随配置导出
            </span>
          </div>

          <button
            type="button"
            data-testid="settings-network-diagnose-btn"
            disabled={!apiClient || networkDiagnosticsLoading}
            onClick={() => void handleDiagnose()}
            className="inline-flex items-center gap-1.5 rounded-[8px] border border-border-soft bg-surface px-[12px] py-[6px] text-[12.5px] font-medium leading-[18px] text-ink-primary transition-colors hover:bg-subtle disabled:cursor-not-allowed disabled:opacity-50"
          >
            {networkDiagnosticsLoading ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin text-brand" />
            ) : (
              <Activity className="h-3.5 w-3.5 text-brand" />
            )}
            <span>{networkDiagnosticsLoading ? '诊断中…' : '一键网络诊断'}</span>
          </button>
        </div>

        <p className="mt-1.5 text-[12px] leading-[18px] text-ink-secondary">
          LLM、Embedding 与云端实时 ASR 共用同一策略；环境变量中的 HTTP_PROXY / HTTPS_PROXY 不会被子进程继承。
        </p>

        {/* Screen J Panel 1: 2x2 Radio-Dot Mode Cards */}
        <div className="mt-[16px] grid grid-cols-1 gap-[12px] sm:grid-cols-2">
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
                  'rounded-[10px] border p-[14px] text-left transition-all',
                  active
                    ? 'border-[1.5px] border-brand bg-callout'
                    : 'border-hairline bg-canvas hover:border-border-soft',
                )}
              >
                <div className="flex items-center gap-[8px]">
                  <span
                    className={cn(
                      'inline-flex h-[12px] w-[12px] shrink-0 items-center justify-center rounded-full border-[1.5px]',
                      active
                        ? 'border-brand bg-brand'
                        : 'border-[#C9CDD4] bg-surface dark:border-[#4B5263]',
                    )}
                    aria-hidden="true"
                  />
                  <span
                    className={cn(
                      'text-[13.5px] font-bold leading-[19px]',
                      active ? 'text-brand dark:text-brand-hover' : 'text-ink-primary',
                    )}
                  >
                    {mode.label}
                  </span>
                </div>
                <p className="mt-[6px] text-[12px] leading-[18px] text-ink-secondary">
                  {mode.desc}
                </p>
              </button>
            );
          })}
        </div>

        {/* Screen J Panel 1: Compact Green Diagnostic Summary Strip */}
        {networkDiagnostics ? (
          <div
            className={cn(
              'mt-[14px] flex flex-wrap items-center gap-x-[20px] gap-y-1.5 rounded-[8px] px-[14px] py-[9px] text-[12px] font-medium leading-[17px]',
              networkDiagnostics.ok
                ? 'bg-success-soft text-[#059669] dark:text-[#34D399]'
                : 'bg-danger-soft text-status-danger',
            )}
          >
            {networkDiagnostics.checks.map((check) => (
              <span
                key={check.id}
                className="tabular-nums-strict inline-flex items-center gap-[6px]"
              >
                <span
                  className={cn(
                    'h-[7px] w-[7px] rounded-full',
                    check.status === 'ok'
                      ? 'bg-status-success'
                      : check.status === 'failed'
                        ? 'bg-status-danger'
                        : 'bg-ink-muted',
                  )}
                />
                <span>
                  {check.service.toUpperCase()} {check.stage.toUpperCase()} {check.latency_ms}ms
                </span>
              </span>
            ))}
          </div>
        ) : null}

        {needsSystemProxy ? (
          <div className="mt-4 rounded-xl border border-hairline bg-subtle/40 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="text-xs font-semibold text-ink-primary">Windows 系统代理</div>
                <p className="mt-0.5 text-[11px] text-ink-secondary">
                  Electron 通过 Chromium session.resolveProxy 解析 WinINET/PAC；
                  修改 Windows 代理后需重启本地引擎生效。PAC 当前以 DashScope
                  目标为主进行解析；若企业 PAC 按域名返回不同代理，请优先使用自定义代理。
                </p>
              </div>
              <Button
                variant="secondary"
                size="xs"
                data-testid="settings-network-refresh-system-proxy"
                disabled={resolvingSystemProxy}
                onClick={() => void refreshSystemProxy()}
              >
                <RefreshCw
                  className={cn('h-3.5 w-3.5', resolvingSystemProxy && 'animate-spin')}
                />
                <span>{resolvingSystemProxy ? '解析中…' : '检测系统代理'}</span>
              </Button>
            </div>
            {systemProxyInfo ? (
              <div
                className={cn(
                  'mt-3 flex items-start gap-2 rounded-lg border px-3 py-2 text-[11px]',
                  systemProxyInfo.state === 'proxy'
                    ? 'border-status-success/25 bg-status-success/10 text-emerald-800 dark:text-emerald-200'
                    : systemProxyInfo.state === 'direct'
                      ? 'border-hairline bg-surface text-ink-secondary'
                      : 'border-status-danger/25 bg-status-danger/10 text-rose-700 dark:text-rose-300',
                )}
              >
                {systemProxyInfo.state === 'proxy' ? (
                  <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-status-success" />
                ) : systemProxyInfo.state === 'direct' ? (
                  <Wifi className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ink-muted" />
                ) : (
                  <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-status-danger" />
                )}
                <span>{systemProxyInfo.message}</span>
              </div>
            ) : null}
          </div>
        ) : null}

        {settings.network.mode === 'custom' ? (
          <div className="mt-4 space-y-4 rounded-xl border border-hairline bg-subtle/40 p-4">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-12">
              <div className="sm:col-span-3">
                <label className="block text-xs font-medium text-ink-secondary">协议</label>
                <select
                  data-testid="settings-network-proxy-protocol"
                  value={proxyProtocol}
                  onChange={(e) => applyProxyEndpoint({ protocol: e.target.value })}
                  className="mt-1.5 h-9 w-full rounded-lg border border-border-soft bg-surface px-2.5 text-xs text-ink-primary"
                >
                  {PROXY_PROTOCOLS.map((item) => (
                    <option key={item.value} value={item.value}>
                      {item.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="sm:col-span-6">
                <label className="block text-xs font-medium text-ink-secondary">代理地址</label>
                <Input
                  data-testid="settings-network-proxy-host"
                  value={proxyHost}
                  onChange={(e) => applyProxyEndpoint({ host: e.target.value })}
                  placeholder="127.0.0.1 或 proxy.company.local"
                  className="mt-1.5"
                />
              </div>
              <div className="sm:col-span-3">
                <label className="block text-xs font-medium text-ink-secondary">端口</label>
                <Input
                  data-testid="settings-network-proxy-port"
                  inputMode="numeric"
                  value={proxyPort}
                  onChange={(e) =>
                    applyProxyEndpoint({ port: e.target.value.replace(/[^\d]/g, '') })
                  }
                  placeholder="7890"
                  className="mt-1.5"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="block text-xs font-medium text-ink-secondary">
                  代理用户名（可选）
                </label>
                <Input
                  data-testid="settings-network-proxy-username"
                  value={settings.network.proxy_username}
                  onChange={(e) => updateNetwork({ proxy_username: e.target.value })}
                  placeholder="仅自定义代理需要时填写"
                  autoComplete="off"
                  className="mt-1.5"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-ink-secondary">
                  代理密码（仅本机加密保存）
                </label>
                <div className="mt-1.5 flex gap-2">
                  <Input
                    data-testid="settings-network-proxy-password"
                    type="password"
                    autoComplete="new-password"
                    value={proxyPasswordDraft}
                    onChange={(e) => setProxyPasswordDraft(e.target.value)}
                    placeholder={
                      settings.network.has_proxy_password
                        ? '已加密保存；留空表示不修改'
                        : '未保存代理密码'
                    }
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
                    ) : (
                      <Lock className="h-3.5 w-3.5" />
                    )}
                    <span>保存</span>
                  </Button>
                </div>
                <div className="mt-1.5 flex items-center gap-2 text-[11px] text-ink-secondary">
                  <span>
                    {settings.network.has_proxy_password
                      ? '本机已保存代理密码'
                      : '未保存代理密码'}
                  </span>
                  {settings.network.has_proxy_password ? (
                    <button
                      type="button"
                      data-testid="settings-network-clear-proxy-password"
                      className="text-status-danger hover:underline"
                      disabled={clearingProxyPassword}
                      onClick={() => void handleClearProxyPassword()}
                    >
                      清除
                    </button>
                  ) : null}
                </div>
              </div>
            </div>

            {customMissingUrl ? (
              <div className="flex items-start gap-2 rounded-lg border border-status-warning/30 bg-status-warning/10 px-3 py-2 text-[11px] text-amber-800 dark:text-amber-200">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>自定义代理模式需要填写协议、地址与端口，否则连通性测试会返回 NETWORK_PROXY_FAILED。</span>
              </div>
            ) : null}
          </div>
        ) : null}

        <div className="mt-4">
          <label className="block text-xs font-medium text-ink-secondary">
            NO_PROXY 直连列表
          </label>
          <Input
            data-testid="settings-network-no-proxy"
            value={settings.network.no_proxy}
            onChange={(e) => updateNetwork({ no_proxy: e.target.value })}
            placeholder="localhost,127.0.0.1,.company.internal"
            className="mt-1.5"
          />
          <p className="mt-1 text-[11px] text-ink-muted">
            localhost、127.0.0.1 与 ::1 永远直连；支持域名后缀与单条 IP/CIDR。
          </p>
        </div>

        <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-hairline pt-4">
          <span className="inline-flex items-center gap-1.5 text-[11.5px] text-ink-muted">
            <ShieldCheck className="h-3.5 w-3.5 text-status-success" />
            <span>
              代理地址与密码属于本机配置，不会进入设置导出包 ·{' '}
              {saving ? '正在保存' : dirty ? '待自动保存' : '已保存'}
            </span>
          </span>
          <div className="flex flex-wrap gap-2">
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
              <span>{restartingEngine ? '重启中…' : '重启引擎使系统代理生效'}</span>
            </Button>
          </div>
        </div>
      </section>

      {networkDiagnosticsError ? (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-xl border border-status-danger/25 bg-status-danger/10 p-4 text-xs text-rose-700 dark:text-rose-300"
        >
          <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{networkDiagnosticsError}</span>
        </div>
      ) : null}

      {networkDiagnostics ? (
        <section className="rounded-xl border border-hairline bg-surface p-5 shadow-soft">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <PlugZap className="h-4 w-4 text-brand dark:text-brand-hover" />
              <h2 className="text-[15px] font-semibold text-ink-primary">网络诊断结果</h2>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="default" size="sm" shape="pill">
                模式：{networkDiagnostics.mode}
              </Badge>
              <Badge
                variant={networkDiagnostics.ok ? 'success' : 'danger'}
                size="sm"
                shape="pill"
              >
                {networkDiagnostics.ok ? '核心链路可达' : '存在失败项'}
              </Badge>
            </div>
          </div>

          <div className="mt-3 rounded-lg bg-subtle/50 px-3 py-2 text-[11px] text-ink-secondary">
            代理：{networkDiagnostics.proxy.configured
              ? `${networkDiagnostics.proxy.source} ${networkDiagnostics.proxy.url}`
              : '未使用代理'}
          </div>

          <div className="mt-4 space-y-2" data-testid="settings-network-diagnostics-list">
            {networkDiagnostics.checks.map((check) => (
              <div
                key={check.id}
                className={cn('rounded-lg border px-3 py-2.5 text-xs', checkStatusTone(check))}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 font-medium">
                    <CheckStatusIcon check={check} />
                    <span>
                      {check.service.toUpperCase()} · {check.stage.toUpperCase()} ·{' '}
                      {check.via === 'proxy' ? '代理路径' : check.via === 'direct' ? '直连路径' : '未发起请求'}
                    </span>
                  </div>
                  <span className="tabular-nums-strict text-[11px] opacity-80">
                    {check.status} · {check.latency_ms}ms
                    {check.code ? ` · ${check.code}` : ''}
                  </span>
                </div>
                <p className="mt-1 leading-relaxed">{check.message}</p>
                {check.advice ? (
                  <p className="mt-1 text-[11px] opacity-80">建议：{check.advice}</p>
                ) : null}
              </div>
            ))}
          </div>
        </section>
      ) : null}
    </div>
  );
}
