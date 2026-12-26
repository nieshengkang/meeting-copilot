import { useCallback, useEffect, useState } from 'react';
import {
  ArrowRight,
  Monitor,
  CircleMinus,
  Database,
  BarChart3,
  BookOpen,
  CalendarDays,
  Check,
  CheckCircle2,
  Copy,
  FileText,
  Info,
  Loader2,
  MessageSquareText,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  Terminal,
  Wrench,
  XCircle,
  Zap,
} from 'lucide-react';
import { toast } from 'sonner';
import { getCopilotBridge } from '../../services/bridgeClient';
import type {
  McpConfigInfo,
  McpProbeErrorKind,
  McpProbeResult,
  McpProbeStepId,
} from '../../types/bridge';
import { SettingsPageHeader, SettingsNoticeStrip, SettingsTabs, SettingsGroup } from './SettingsSectionLayout';
import { Badge, Button, cn } from '../ui';

type ClientSnippetTab = 'claudeDesktop' | 'cursor' | 'deepseekHarness';

const CLIENT_TABS: ReadonlyArray<{
  id: ClientSnippetTab;
  label: string;
  targetPath: string;
}> = [
    {
      id: 'claudeDesktop',
      label: 'Claude Desktop',
      targetPath: '%APPDATA%\\Claude\\claude_desktop_config.json',
    },
    {
      id: 'cursor',
      label: 'Cursor',
      targetPath: '~/.cursor/mcp.json',
    },
    {
      id: 'deepseekHarness',
      label: 'DeepSeek Harness',
      targetPath: 'dsh-bundles/<name>/cordis.patch.yml',
    },
  ];

const ERROR_KIND_LABELS: Record<McpProbeErrorKind, string> = {
  launcher_not_found: '找不到启动器',
  db_not_found: '数据库不存在',
  db_unreadable: '数据库不可读',
  unsafe_path: '路径含非法字符',
  spawn_failed: '进程启动失败',
  handshake_timeout: '握手超时',
  protocol_error: '协议响应异常',
  process_exited: '进程提前退出',
};

const DEFAULT_STEPS: ReadonlyArray<{ id: McpProbeStepId; label: string; }> = [
  { id: 'spawn', label: '启动子进程' },
  { id: 'initialize', label: '协议握手' },
  { id: 'tools_list', label: '读取工具列表' },
  { id: 'close', label: '关闭并清理' },
];

const TOOL_VISUAL_META: Record<
  string,
  {
    icon: typeof Wrench;
    zhTitle: string;
    zhDesc: string;
  }
> = {
  list_meetings: {
    icon: CalendarDays,
    zhTitle: '会议列表',
    zhDesc: '按时间倒序列出本地会议的标题、状态与条数统计',
  },
  get_meeting: {
    icon: Info,
    zhTitle: '会议详情',
    zhDesc: '查看单场会议的元数据及参会说话人列表',
  },
  get_transcript: {
    icon: MessageSquareText,
    zhTitle: '逐句转写',
    zhDesc: '分页读取会议转写记录，每页最多 200 句',
  },
  get_summary: {
    icon: FileText,
    zhTitle: '会后纪要',
    zhDesc: '读取单场会议已生成的 Markdown 纪要全文',
  },
  search_meetings: {
    icon: Search,
    zhTitle: '转写搜索',
    zhDesc: '按关键词跨会议全文检索历史转写内容',
  },
  search_kb: {
    icon: BookOpen,
    zhTitle: '知识库检索',
    zhDesc: '仅做本地 BM25 关键词检索，不联网、不调向量',
  },
  list_terms: {
    icon: Sparkles,
    zhTitle: '术语表',
    zhDesc: '列出已启用知识库的专有名词与释义（可按库筛选）',
  },
  get_usage: {
    icon: BarChart3,
    zhTitle: '用量统计',
    zhDesc: '查看本地用量汇总（总量 / 按服务商模型 / 按日）',
  },
};

const DEFAULT_TOOL_VISUAL = {
  icon: Wrench,
  zhTitle: '',
  zhDesc: '',
};

export function McpSettingsPanel() {
  const bridge = getCopilotBridge();
  const hasMcpBridge = Boolean(bridge?.getMcpConfigInfo && bridge?.testMcpConnection);

  const [configInfo, setConfigInfo] = useState<McpConfigInfo | null>(null);
  const [configError, setConfigError] = useState<string | null>(null);
  const [loadingConfig, setLoadingConfig] = useState(false);

  const [testing, setTesting] = useState(false);
  const [probeResult, setProbeResult] = useState<McpProbeResult | null>(null);

  const [activeClientTab, setActiveClientTab] =
    useState<ClientSnippetTab>('claudeDesktop');
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const loadConfig = useCallback(async () => {
    if (!bridge?.getMcpConfigInfo) {
      return;
    }
    setLoadingConfig(true);
    setConfigError(null);
    try {
      const info = await bridge.getMcpConfigInfo();
      setConfigInfo(info);
    } catch (err) {
      setConfigError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoadingConfig(false);
    }
  }, [bridge]);

  useEffect(() => {
    void loadConfig();
  }, [loadConfig]);

  const handleTestConnection = useCallback(async () => {
    if (!bridge?.testMcpConnection || testing) {
      return;
    }
    setProbeResult(null);
    setTesting(true);
    try {
      const result = await bridge.testMcpConnection();
      setProbeResult(result);
      if (result.ok) {
        toast.success(
          `MCP 自检通过：${result.serverInfo?.name ?? 'meeting-copilot-mcp'}（${result.toolCount} 个只读工具）`,
        );
      } else {
        toast.error(result.errorMessage || 'MCP 自检失败');
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setProbeResult({
        ok: false,
        checkedAt: Date.now(),
        durationMs: 0,
        mode: configInfo?.mode ?? 'development',
        command: configInfo?.command ?? '',
        dbPath: configInfo?.dbPath ?? '',
        tools: [],
        toolCount: 0,
        errorKind: 'spawn_failed',
        errorMessage: `调用自检 IPC 失败：${message}`,
        steps: [
          {
            id: 'spawn',
            label: '启动 MCP 子进程',
            state: 'error',
            durationMs: 0,
            detail: message,
          },
        ],
      });
      toast.error(`MCP 自检失败：${message}`);
    } finally {
      setTesting(false);
    }
  }, [bridge, configInfo, testing]);

  const handleCopy = useCallback(async (key: string, text: string, label: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      toast.success(`已复制${label}`);
      setTimeout(() => {
        setCopiedKey((curr) => (curr === key ? null : curr));
      }, 1800);
    } catch {
      toast.error('复制失败，请手动选中复制');
    }
  }, []);

  const statusBadge = testing ? (
    <Badge
      variant="brand"
      size="sm"
      shape="pill"
      data-testid="mcp-status-badge"
      className="border border-brand/25 bg-white/80 backdrop-blur-md dark:bg-surface/80"
    >
      <Loader2 className="h-3 w-3 animate-spin" />
      <span>正在握手自检…</span>
    </Badge>
  ) : probeResult?.ok ? (
    <Badge
      variant="success"
      size="sm"
      shape="pill"
      data-testid="mcp-status-badge"
      className="border border-emerald-500/25 bg-emerald-50/90 backdrop-blur-md dark:bg-emerald-500/15"
    >
      <CheckCircle2 className="h-3 w-3" />
      <span>本机自检通过</span>
    </Badge>
  ) : probeResult ? (
    <Badge
      variant="danger"
      size="sm"
      shape="pill"
      data-testid="mcp-status-badge"
      className="border border-status-danger/25 bg-rose-50/90 backdrop-blur-md dark:bg-status-danger/15"
    >
      <XCircle className="h-3 w-3" />
      <span>
        自检失败
        {probeResult.errorKind ? ` · ${ERROR_KIND_LABELS[probeResult.errorKind]}` : ''}
      </span>
    </Badge>
  ) : (
    <Badge
      variant="default"
      size="sm"
      shape="pill"
      data-testid="mcp-status-badge"
      className="border border-border-soft/80 bg-white/75 backdrop-blur-md dark:bg-subtle/80"
    >
      <span>待自检</span>
    </Badge>
  );

  const currentTabMeta =
    CLIENT_TABS.find((t) => t.id === activeClientTab) ?? CLIENT_TABS[0];
  const currentSnippet = configInfo?.configSnippets[activeClientTab] ?? '';
  const [page, setPage] = useState<'test' | 'config'>('test');
  const command = configInfo ? [configInfo.command, ...configInfo.args].join(' ') : '';
  const stepsById = new Map(probeResult?.steps.map(s => [s.id, s]) ?? []);
  return (
    <div data-testid="settings-panel-mcp" className="space-y-5">
      <SettingsPageHeader title="MCP 智能体接入"
        description="仅向受信任的客户端提供配置。进程按需启动，只读访问本机数据，不监听网络端口。"
        actions={<>
          <Button variant="secondary" data-testid="mcp-refresh-config-btn" disabled={!hasMcpBridge || loadingConfig || testing}
            onClick={() => void loadConfig()}><RefreshCw size={15} className={loadingConfig ? 'animate-spin' : ''} />刷新路径</Button>
          <Button variant="primary" data-testid="mcp-test-connection-btn" disabled={!hasMcpBridge || testing}
            onClick={() => { setPage('test'); void handleTestConnection(); }}>
            {testing ? <Loader2 className="animate-spin" size={15} /> : <Zap size={15} />}
            {testing ? '测试中…' : probeResult && !probeResult.ok ? '重新测试' : '测试连接'}
          </Button>
        </>}
      />
      <SettingsTabs value={page} onChange={setPage} label="MCP 接入" options={[['test', '本机自检'], ['config', '客户端配置']]} />
      {!hasMcpBridge && <SettingsNoticeStrip data-testid="mcp-bridge-unavailable" tone="warning">请在桌面客户端中查看本机路径和执行连接自检。</SettingsNoticeStrip>}
      {configError && <SettingsNoticeStrip role="alert" tone="danger">读取本机配置失败，{configError}</SettingsNoticeStrip>}
      <div hidden={page !== 'test'} className="space-y-5">
        <div className="flex items-center justify-between gap-3 py-1" data-testid="mcp-topology-card">
          <div className="flex items-center gap-3"><Monitor size={22} className="text-brand" /><div>客户端<p className="text-[13px] text-ink-muted">发起本机连接</p></div></div>
          <ArrowRight size={16} className="text-ink-muted" />
          <div className="flex items-center gap-3"><Terminal size={22} className="text-speaker-purple" /><div>MCP 只读服务<p className="text-[13px] text-ink-muted">stdio · JSON-RPC 2.0</p></div></div>
          <ArrowRight size={16} className="text-ink-muted" />
          <div className="flex items-center gap-3"><Database size={22} className="text-status-success" /><div>SQLite 数据库<p className="text-[13px] text-ink-muted">{!configInfo ? '待检测' : configInfo.dbReadable ? '只读模式' : configInfo.dbExists ? '数据库不可读' : '尚未初始化'}</p></div></div>
        </div>
        <div className="rounded-xl bg-subtle px-5 py-4">
          <div className="flex flex-wrap items-center gap-3 text-[13px]" role="status">
            {statusBadge}
            {probeResult?.ok ? <span data-testid="mcp-probe-success-summary" className="text-ink-secondary">
              {probeResult.serverInfo?.name} {probeResult.serverInfo?.version} · {probeResult.toolCount} 个工具 · 自检耗时 {probeResult.durationMs} ms
            </span> : <span data-testid="mcp-kpi-row" className="text-ink-secondary">{testing ? '等待协议响应' : '按需启动，用完即退'}</span>}
            <button type="button" className="ml-auto font-medium text-brand" onClick={() => setPage('config')}>查看客户端配置 →</button>
          </div>
          <div className="mt-5 grid grid-cols-4 gap-2">
            {DEFAULT_STEPS.map(({ id, label }) => {
              const step = stepsById.get(id);
              return <div key={id} data-testid={`mcp-step-${id}`} className="flex items-center gap-2 text-[13px]" title={step?.detail}>
                {step?.state === 'ok' ? <CheckCircle2 size={17} className="text-status-success" /> : step?.state === 'error' ? <XCircle size={17} className="text-status-danger" /> : <CircleMinus size={17} className="text-ink-muted" />}
                {label}
              </div>;
            })}
          </div>
          {probeResult && <details className="mt-4 text-[13px] text-ink-secondary">
            <summary className="cursor-pointer">自检详情 · {new Date(probeResult.checkedAt).toLocaleTimeString()}</summary>
            <p className="mt-2">协议版本　{probeResult.protocolVersion ?? '未获取'}</p>
            {probeResult.steps.map(step => <p key={step.id} className="mt-1 break-all">{step.label}　{step.durationMs} ms　{step.detail}</p>)}
          </details>}
        </div>
        {probeResult && !probeResult.ok && <SettingsNoticeStrip tone="danger" role="alert" data-testid="mcp-probe-error">
          {probeResult.errorMessage}
          {probeResult.stderrSnippet && <pre className="mt-2 max-h-24 overflow-auto">{probeResult.stderrSnippet}</pre>}
        </SettingsNoticeStrip>}
        <SettingsGroup title="只读工具">
          {probeResult?.ok && probeResult.tools.length > 0 ? (
            <div data-testid="mcp-tools-list" className="grid grid-cols-2 gap-2.5">
              {probeResult.tools.map(tool => {
                const { icon: Icon, zhTitle, zhDesc } = TOOL_VISUAL_META[tool.name] ?? DEFAULT_TOOL_VISUAL;
                return <div key={tool.name} data-testid={`mcp-tool-item-${tool.name}`} title={zhDesc || tool.description}
                  className="flex min-h-14 flex-wrap items-center gap-x-3 rounded-lg bg-subtle px-4 py-2">
                  <Icon size={17} className="text-brand" /><span className="font-medium">{zhTitle || tool.name}</span>
                  <code className="ml-auto text-[13px] text-ink-secondary">{tool.name}</code>
                </div>;
              })}
            </div>
          ) : <div data-testid="mcp-tools-empty" className="rounded-xl border border-dashed border-border-soft px-6 py-10 text-center text-sm text-ink-muted">
            {testing ? '正在读取本机工具列表…' : '点击「测试连接」，自检成功后将在这里显示服务返回的工具。'}
          </div>}
        </SettingsGroup>
      </div>
      <div hidden={page !== 'config'}>
        <section className="flex flex-col">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Terminal className="h-4 w-4 text-brand dark:text-brand-hover" />
              <h3 className="text-[14.5px] font-semibold text-ink-primary">
                本机接入与客户端配置
              </h3>
            </div>
            {configInfo ? (
              <Badge
                variant={configInfo.mode === 'packaged' ? 'brand' : 'default'}
                size="sm"
                shape="pill"
                data-testid="mcp-launch-mode-badge"
              >
                {configInfo.mode === 'packaged' ? '打包安装版' : '源码开发态'}
              </Badge>
            ) : null}
          </div>

          {configInfo ? (
            <div className="mt-3.5 flex flex-1 flex-col gap-3">
              {/* Segmented Pill Tabs */}
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div
                  className="inline-flex rounded-lg bg-subtle p-0.5 dark:bg-subtle"
                  role="tablist"
                  aria-label="MCP 客户端配置片段"
                >
                  {CLIENT_TABS.map((tab) => (
                    <button
                      key={tab.id}
                      type="button"
                      role="tab"
                      aria-selected={activeClientTab === tab.id}
                      data-testid={`mcp-snippet-tab-${tab.id}`}
                      onClick={() => setActiveClientTab(tab.id)}
                      className={cn(
                        'rounded-lg px-2.5 py-1 text-[13px] font-medium transition-all',
                        activeClientTab === tab.id
                          ? 'bg-surface text-ink-primary shadow-sm'
                          : 'text-ink-secondary hover:text-ink-primary',
                      )}
                    >
                      {tab.label}
                    </button>
                  ))}
                </div>
                <Button
                  variant="secondary"
                  size="xs"
                  data-testid="mcp-copy-snippet-btn"
                  className="rounded-lg"
                  onClick={() =>
                    void handleCopy(
                      `snippet-${activeClientTab}`,
                      currentSnippet,
                      `${currentTabMeta.label} 配置片段`,
                    )
                  }
                >
                  {copiedKey === `snippet-${activeClientTab}` ? (
                    <Check className="h-3 w-3 text-emerald-600" />
                  ) : (
                    <Copy className="h-3 w-3" />
                  )}
                  <span>复制配置片段</span>
                </Button>
              </div>
              <pre data-testid="mcp-config-snippet" className="max-h-[36vh] overflow-auto rounded-xl bg-subtle p-5 text-[13px] leading-6 text-ink-secondary">{currentSnippet}</pre>
              <p className="text-[13px] text-ink-secondary">配置文件　{currentTabMeta.targetPath}</p>
              <div className="flex items-center justify-between gap-4 border-t border-hairline pt-4">
                <div className="min-w-0">
                  <h4 className="font-medium">本机启动命令</h4>
                  <code data-testid="mcp-command-value" className="break-all text-[13px] text-ink-secondary">{command}</code>
                </div>
                <Button size="sm" data-testid="mcp-copy-command-btn" onClick={() => void handleCopy('command', command, '启动命令')}>
                  {copiedKey === 'command' ? <Check size={15} /> : <Copy size={15} />}复制命令
                </Button>
              </div>
              <p className="break-all text-[13px] text-ink-secondary">数据目录　{configInfo.dataDir}</p>
            </div>
          ) : <p className="mt-4 text-ink-secondary">{loadingConfig ? '正在读取本机启动路径…' : '暂时无法获取配置片段。'}</p>}
        </section>
      </div>
      <div className="flex items-center gap-2 border-t border-hairline pt-4 text-[13px] text-ink-secondary">
        <ShieldCheck size={16} />知识库仅使用本地关键词检索。工具不提供解释、追问、声纹和密钥。
      </div>
    </div>
  );
}
