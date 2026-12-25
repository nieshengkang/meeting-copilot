import { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowUpRight,
  BarChart3,
  BookOpen,
  CalendarDays,
  Check,
  CheckCircle2,
  Copy,
  FileText,
  Info,
  Loader2,
  Lock,
  MessageSquareText,
  PlugZap,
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

const DEFAULT_STEPS: ReadonlyArray<{ id: McpProbeStepId; label: string }> = [
  { id: 'spawn', label: '启动子进程' },
  { id: 'initialize', label: 'initialize 握手' },
  { id: 'tools_list', label: 'tools/list 读取' },
  { id: 'close', label: '关闭并清理' },
];

const EQ_BAR_HEIGHTS = [
  38, 62, 48, 86, 54, 72, 96, 60, 44, 78, 92, 66, 50, 82, 58, 70, 42, 64,
];

const MCP_DOCS_PATH = 'docs/09-deployment/02-本地只读MCP-Server配置指南-v1.0.md';

const TOOL_VISUAL_META: Record<
  string,
  {
    icon: typeof Wrench;
    tileClass: string;
    iconClass: string;
    zhTitle: string;
    zhDesc: string;
  }
> = {
  list_meetings: {
    icon: CalendarDays,
    tileClass: 'from-blue-500/18 via-blue-400/10 to-indigo-400/18 border-blue-200/80 dark:border-blue-500/30',
    iconClass: 'text-blue-600 dark:text-blue-400',
    zhTitle: '会议列表',
    zhDesc: '按时间倒序列出本地会议的标题、状态与条数统计',
  },
  get_meeting: {
    icon: Info,
    tileClass: 'from-indigo-500/18 via-indigo-400/10 to-violet-400/18 border-indigo-200/80 dark:border-indigo-500/30',
    iconClass: 'text-indigo-600 dark:text-indigo-400',
    zhTitle: '会议详情',
    zhDesc: '查看单场会议的元数据及参会说话人列表',
  },
  get_transcript: {
    icon: MessageSquareText,
    tileClass: 'from-sky-500/18 via-cyan-400/10 to-blue-400/18 border-sky-200/80 dark:border-sky-500/30',
    iconClass: 'text-sky-600 dark:text-sky-400',
    zhTitle: '逐句转写',
    zhDesc: '分页读取会议转写记录，每页最多 200 句',
  },
  get_summary: {
    icon: FileText,
    tileClass: 'from-violet-500/18 via-purple-400/10 to-fuchsia-400/15 border-violet-200/80 dark:border-violet-500/30',
    iconClass: 'text-violet-600 dark:text-violet-400',
    zhTitle: '会后纪要',
    zhDesc: '读取单场会议已生成的 Markdown 纪要全文',
  },
  search_meetings: {
    icon: Search,
    tileClass: 'from-cyan-500/18 via-teal-400/10 to-sky-400/18 border-cyan-200/80 dark:border-cyan-500/30',
    iconClass: 'text-cyan-600 dark:text-cyan-400',
    zhTitle: '转写搜索',
    zhDesc: '按关键词跨会议全文检索历史转写内容',
  },
  search_kb: {
    icon: BookOpen,
    tileClass: 'from-emerald-500/18 via-teal-400/10 to-green-400/18 border-emerald-200/80 dark:border-emerald-500/30',
    iconClass: 'text-emerald-600 dark:text-emerald-400',
    zhTitle: '知识库检索',
    zhDesc: '仅做本地 BM25 关键词检索，不联网、不调向量',
  },
  list_terms: {
    icon: Sparkles,
    tileClass: 'from-amber-500/18 via-orange-400/10 to-yellow-400/18 border-amber-200/80 dark:border-amber-500/30',
    iconClass: 'text-amber-600 dark:text-amber-400',
    zhTitle: '术语表',
    zhDesc: '列出已启用知识库的专有名词与释义（可按库筛选）',
  },
  get_usage: {
    icon: BarChart3,
    tileClass: 'from-teal-500/18 via-emerald-400/10 to-cyan-400/18 border-teal-200/80 dark:border-teal-500/30',
    iconClass: 'text-teal-600 dark:text-teal-400',
    zhTitle: '用量统计',
    zhDesc: '查看本地用量汇总（总量 / 按服务商模型 / 按日）',
  },
};

const DEFAULT_TOOL_VISUAL = {
  icon: Wrench,
  tileClass: 'from-slate-400/16 to-blue-400/14 border-border-soft',
  iconClass: 'text-brand dark:text-brand-hover',
  zhTitle: '',
  zhDesc: '',
};

function formatTime(tsMs: number): string {
  try {
    return new Date(tsMs).toLocaleTimeString('zh-CN', {
      hour12: false,
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    });
  } catch {
    return '';
  }
}

/* Crisp frosted-3D isometric SVG icons for the 3-node topology hero */
function AgentPrismIcon() {
  return (
    <svg viewBox="0 0 48 48" className="h-10 w-10 shrink-0" aria-hidden="true">
      <defs>
        <linearGradient id="xqAgentTop" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor="#93C5FD" />
          <stop offset="100%" stopColor="#3B82F6" />
        </linearGradient>
        <linearGradient id="xqAgentLeft" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#60A5FA" />
          <stop offset="100%" stopColor="#2563EB" />
        </linearGradient>
        <linearGradient id="xqAgentRight" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#A5B4FC" />
          <stop offset="100%" stopColor="#4F46E5" />
        </linearGradient>
      </defs>
      <polygon points="24,6 40,15 24,24 8,15" fill="url(#xqAgentTop)" opacity="0.92" />
      <polygon points="8,15 24,24 24,42 8,33" fill="url(#xqAgentLeft)" opacity="0.88" />
      <polygon points="40,15 24,24 24,42 40,33" fill="url(#xqAgentRight)" opacity="0.86" />
      <polygon points="24,9.5 35.5,16 24,22.5 12.5,16" fill="#FFFFFF" opacity="0.28" />
      <circle cx="24" cy="24" r="3.2" fill="#FFFFFF" opacity="0.9" />
    </svg>
  );
}

function McpChipIcon({ ok, failed }: { ok: boolean; failed: boolean }) {
  const c1 = failed ? '#FCA5A5' : ok ? '#5EEAD4' : '#93C5FD';
  const c2 = failed ? '#DC2626' : ok ? '#0D9488' : '#2563EB';
  return (
    <svg viewBox="0 0 56 56" className="h-12 w-12 shrink-0" aria-hidden="true">
      <defs>
        <linearGradient id="xqChipBody" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor={c1} />
          <stop offset="100%" stopColor={c2} />
        </linearGradient>
        <linearGradient id="xqChipGloss" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#FFFFFF" stopOpacity="0.55" />
          <stop offset="100%" stopColor="#FFFFFF" stopOpacity="0.06" />
        </linearGradient>
      </defs>
      {/* Subtle pins */}
      <g stroke={c2} strokeWidth="2.4" strokeLinecap="round" opacity="0.55">
        <line x1="20" y1="6" x2="20" y2="12" />
        <line x1="28" y1="6" x2="28" y2="12" />
        <line x1="36" y1="6" x2="36" y2="12" />
        <line x1="20" y1="44" x2="20" y2="50" />
        <line x1="28" y1="44" x2="28" y2="50" />
        <line x1="36" y1="44" x2="36" y2="50" />
        <line x1="6" y1="20" x2="12" y2="20" />
        <line x1="6" y1="28" x2="12" y2="28" />
        <line x1="6" y1="36" x2="12" y2="36" />
        <line x1="44" y1="20" x2="50" y2="20" />
        <line x1="44" y1="28" x2="50" y2="28" />
        <line x1="44" y1="36" x2="50" y2="36" />
      </g>
      <rect
        x="11"
        y="11"
        width="34"
        height="34"
        rx="10"
        fill="url(#xqChipBody)"
        transform="rotate(-8 28 28)"
      />
      <rect
        x="14.5"
        y="14.5"
        width="27"
        height="27"
        rx="7.5"
        fill="url(#xqChipGloss)"
        stroke="#FFFFFF"
        strokeOpacity="0.6"
        strokeWidth="1.2"
        transform="rotate(-8 28 28)"
      />
      <path
        d="M21 29.5 L26 24.5 L30.5 29 L35.5 22.5"
        fill="none"
        stroke="#FFFFFF"
        strokeWidth="2.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="35.5" cy="22.5" r="2.2" fill="#FFFFFF" />
    </svg>
  );
}

function DatabaseCylinderIcon({ readable }: { readable: boolean }) {
  const top = readable ? '#5EEAD4' : '#FCD34D';
  const mid = readable ? '#14B8A6' : '#F59E0B';
  const dark = readable ? '#0F766E' : '#B45309';
  return (
    <svg viewBox="0 0 48 48" className="h-10 w-10 shrink-0" aria-hidden="true">
      <defs>
        <linearGradient id="xqDbSide" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0%" stopColor={dark} stopOpacity="0.9" />
          <stop offset="50%" stopColor={mid} stopOpacity="0.88" />
          <stop offset="100%" stopColor={dark} stopOpacity="0.92" />
        </linearGradient>
      </defs>
      <path
        d="M9,14 v20 c0,4.4 6.7,8 15,8 s15,-3.6 15,-8 v-20 z"
        fill="url(#xqDbSide)"
      />
      <ellipse cx="24" cy="14" rx="15" ry="7" fill={top} />
      <ellipse cx="24" cy="14" rx="11.5" ry="4.4" fill="#FFFFFF" opacity="0.32" />
      <path
        d="M9,24 c0,3.9 6.7,7 15,7 s15,-3.1 15,-7"
        fill="none"
        stroke="#FFFFFF"
        strokeOpacity="0.48"
        strokeWidth="1.6"
      />
      <path
        d="M9,32 c0,3.9 6.7,7 15,7 s15,-3.1 15,-7"
        fill="none"
        stroke="#FFFFFF"
        strokeOpacity="0.34"
        strokeWidth="1.4"
      />
    </svg>
  );
}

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
      if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
      }
      setCopiedKey(key);
      toast.success(`已复制${label}`);
      setTimeout(() => {
        setCopiedKey((curr) => (curr === key ? null : curr));
      }, 1800);
    } catch {
      toast.error('复制失败，请手动选中复制');
    }
  }, []);

  const flowClass = testing
    ? ''
    : probeResult?.ok
      ? 'mc-flow-teal'
      : probeResult && !probeResult.ok
        ? 'mc-flow-amber'
        : 'mc-flow-idle';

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

  const serverName =
    probeResult?.serverInfo?.name ?? configInfo?.serverMeta.name ?? 'meeting-copilot-mcp';
  const serverVersion =
    probeResult?.serverInfo?.version ?? configInfo?.serverMeta.version ?? '1.0.0';
  const protocolVersion =
    probeResult?.protocolVersion ?? configInfo?.serverMeta.protocolVersion ?? '2025-06-18';

  const currentTabMeta =
    CLIENT_TABS.find((t) => t.id === activeClientTab) ?? CLIENT_TABS[0];
  const currentSnippet = configInfo?.configSnippets[activeClientTab] ?? '';
  const stepsById = new Map(probeResult?.steps.map((s) => [s.id, s]) ?? []);

  const maxStepMs = Math.max(
    1,
    ...(probeResult?.steps.map((s) => s.durationMs) ?? [1]),
  );

  return (
    <div data-testid="settings-panel-mcp" className="space-y-4">
      {/* =================================================================
          Layer 1: Hero Glassmorphism Topology Stage (Xiaoqi Style A + B)
         ================================================================= */}
      <section className="mc-mcp-hero rounded-[20px] border border-white/90 p-5 dark:border-white/10">
        {/* Decorative fluid glass ribbon backdrop */}
        <svg
          viewBox="0 0 960 320"
          preserveAspectRatio="none"
          className="pointer-events-none absolute inset-0 h-full w-full opacity-55 dark:opacity-30"
          aria-hidden="true"
        >
          <defs>
            <linearGradient id="xqRibbonA" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" stopColor="#93C5FD" stopOpacity="0.42" />
              <stop offset="50%" stopColor="#C4B5FD" stopOpacity="0.28" />
              <stop offset="100%" stopColor="#5EEAD4" stopOpacity="0.34" />
            </linearGradient>
            <linearGradient id="xqRibbonB" x1="1" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#2DD4BF" stopOpacity="0.24" />
              <stop offset="100%" stopColor="#60A5FA" stopOpacity="0.06" />
            </linearGradient>
          </defs>
          <path
            d="M-40,210 C160,90 360,290 560,150 C730,30 850,180 1000,90 L1000,320 L-40,320 Z"
            fill="url(#xqRibbonA)"
          />
          <path
            d="M-20,60 C210,170 430,-10 660,130 C820,220 910,120 1000,170 L1000,0 L-20,0 Z"
            fill="url(#xqRibbonB)"
          />
        </svg>

        <div className="relative z-10">
          {/* Hero Header */}
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2.5">
                <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-[10px] bg-gradient-to-br from-[#2468F2] to-[#5B5CE6] text-white shadow-[0_6px_16px_rgba(36,104,242,0.3)]">
                  <PlugZap className="h-4 w-4" />
                </span>
                <h2 className="text-[17px] font-semibold tracking-tight text-ink-primary">
                  本地只读 MCP Server
                </h2>
                {statusBadge}
              </div>
              <p className="mt-1.5 pl-[42px] text-xs leading-relaxed text-ink-secondary">
                stdio JSON-RPC 2.0 协议 · 供 Claude Desktop / Cursor / DeepSeek Harness 安全读取本地会议数据 · 不常驻、零端口、无需 Token
              </p>
            </div>

            <div className="flex shrink-0 items-center gap-2">
              {hasMcpBridge ? (
                <button
                  type="button"
                  data-testid="mcp-refresh-config-btn"
                  disabled={loadingConfig || testing}
                  onClick={() => void loadConfig()}
                  className="inline-flex h-9 items-center gap-1.5 rounded-full border border-white/85 bg-white/75 px-3.5 text-xs font-medium text-ink-secondary backdrop-blur-md transition-all hover:bg-white hover:text-ink-primary disabled:opacity-50 dark:border-white/15 dark:bg-surface/65 dark:hover:bg-surface"
                >
                  <RefreshCw className={cn('h-3.5 w-3.5', loadingConfig && 'animate-spin')} />
                  <span>刷新路径</span>
                </button>
              ) : null}
              <button
                type="button"
                data-testid="mcp-test-connection-btn"
                disabled={!hasMcpBridge || testing}
                onClick={() => void handleTestConnection()}
                className="inline-flex h-9 items-center gap-1.5 rounded-full bg-gradient-to-r from-[#2468F2] to-[#3B82F6] px-4 text-xs font-semibold text-white shadow-[0_8px_20px_-4px_rgba(36,104,242,0.45)] transition-all hover:-translate-y-[0.5px] hover:shadow-[0_10px_24px_-4px_rgba(36,104,242,0.55)] disabled:translate-y-0 disabled:opacity-55"
              >
                {testing ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Zap className="h-3.5 w-3.5" />
                )}
                <span>{testing ? '正在测试…' : '测试连接'}</span>
              </button>
            </div>
          </div>

          {!hasMcpBridge ? (
            <div
              data-testid="mcp-bridge-unavailable"
              className="mt-4 flex items-start gap-2 rounded-[12px] border border-amber-300/60 bg-amber-50/85 px-3.5 py-2.5 text-xs text-amber-800 backdrop-blur-md dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200"
            >
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span>
                当前为浏览器预览环境，MCP 自检与本机路径探测仅在 Electron 桌面客户端中可用。
              </span>
            </div>
          ) : null}

          {configError ? (
            <div
              role="alert"
              className="mt-4 flex items-start gap-2 rounded-[12px] border border-status-danger/30 bg-rose-50/90 px-3.5 py-2.5 text-xs text-rose-700 backdrop-blur-md dark:bg-status-danger/15 dark:text-rose-300"
            >
              <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span>读取 MCP 本机配置失败：{configError}</span>
            </div>
          ) : null}

          {/* Floating 3D-feel 3-Node Topology Stage */}
          <div
            data-testid="mcp-topology-card"
            className="mt-5 grid grid-cols-1 items-center gap-3 md:grid-cols-[minmax(0,1fr)_88px_minmax(0,1.22fr)_88px_minmax(0,1fr)]"
          >
            {/* Node 1: Agent / Self-Check Probe */}
            <div
              className={cn(
                'mc-mcp-glass rounded-[16px] px-4 py-3.5 transition-all',
                testing && 'mc-node-active ring-1 ring-brand/45',
                probeResult?.ok && 'ring-1 ring-teal-500/30',
              )}
            >
              <div className="flex items-center gap-3">
                <AgentPrismIcon />
                <div className="min-w-0">
                  <div className="truncate text-[13px] font-semibold text-ink-primary">
                    智能体 / 自检探针
                  </div>
                  <div className="mt-0.5 truncate text-[11px] text-ink-muted">
                    {testing ? '发送 initialize…' : '按需拉起 · 用完即退'}
                  </div>
                </div>
              </div>
            </div>

            {/* Wire 1: stdio RPC water-flow */}
            <div className={cn('hidden flex-col items-center md:flex', flowClass)}>
              <span className="mb-1.5 rounded-full border border-white/80 bg-white/75 px-2 py-0.5 text-[10px] font-semibold text-ink-secondary shadow-sm backdrop-blur dark:border-white/10 dark:bg-surface/75">
                stdio RPC
              </span>
              <svg
                viewBox="0 0 88 18"
                className="h-[18px] w-full overflow-visible"
                aria-hidden="true"
              >
                <line x1="2" y1="9" x2="86" y2="9" className="mc-wire-flow-tube" />
                <line x1="2" y1="9" x2="86" y2="9" className="mc-wire-flow-wave" />
                <line x1="2" y1="9" x2="86" y2="9" className="mc-wire-flow-sheen" />
              </svg>
            </div>

            {/* Node 2: Core Hero MCP Server Chip */}
            <div
              className={cn(
                'mc-mcp-glass rounded-[18px] px-4 py-4 transition-all',
                testing && 'mc-node-active ring-2 ring-brand/55',
                probeResult?.ok && 'mc-node-focus ring-2 ring-teal-500/45',
                probeResult && !probeResult.ok && 'ring-2 ring-status-danger/45',
              )}
            >
              <div className="flex items-center gap-3">
                <McpChipIcon
                  ok={Boolean(probeResult?.ok)}
                  failed={Boolean(probeResult && !probeResult.ok)}
                />
                <div className="min-w-0 flex-1">
                  <div className="truncate font-mono text-[13.5px] font-bold tracking-tight text-ink-primary">
                    {serverName}
                  </div>
                  <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-ink-muted">
                    <span className="rounded-md bg-brand-soft/85 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-brand dark:bg-brand/20 dark:text-brand-bright">
                      v{serverVersion}
                    </span>
                    <span className="font-mono text-[10.5px]">{protocolVersion}</span>
                  </div>
                </div>
              </div>
            </div>

            {/* Wire 2: mode=ro water-flow */}
            <div className={cn('hidden flex-col items-center md:flex', flowClass)}>
              <span className="mb-1.5 rounded-full border border-white/80 bg-white/75 px-2 py-0.5 text-[10px] font-semibold text-ink-secondary shadow-sm backdrop-blur dark:border-white/10 dark:bg-surface/75">
                mode=ro
              </span>
              <svg
                viewBox="0 0 88 18"
                className="h-[18px] w-full overflow-visible"
                aria-hidden="true"
              >
                <line x1="2" y1="9" x2="86" y2="9" className="mc-wire-flow-tube" />
                <line x1="2" y1="9" x2="86" y2="9" className="mc-wire-flow-wave" />
                <line x1="2" y1="9" x2="86" y2="9" className="mc-wire-flow-sheen" />
              </svg>
            </div>

            {/* Node 3: SQLite Read-only Cylinder */}
            <div
              className={cn(
                'mc-mcp-glass rounded-[16px] px-4 py-3.5 transition-all',
                configInfo && !configInfo.dbReadable && 'ring-1 ring-amber-400/50',
                probeResult?.ok && 'ring-1 ring-teal-500/30',
              )}
            >
              <div className="flex items-center gap-3">
                <DatabaseCylinderIcon readable={configInfo ? configInfo.dbReadable : true} />
                <div className="min-w-0">
                  <div className="truncate text-[13px] font-semibold text-ink-primary">
                    SQLite 只读库
                  </div>
                  <div className="mt-0.5 truncate text-[11px] text-ink-muted">
                    {configInfo
                      ? configInfo.dbReadable
                        ? '已就绪 · query_only'
                        : configInfo.dbExists
                          ? '存在但不可读'
                          : '尚未初始化'
                      : 'meeting_copilot.db'}
                  </div>
                </div>
              </div>
            </div>
          </div>

          {/* Embedded Frosted 4-Step Handshake Progress Rail */}
          <div className="mc-mcp-glass mt-4 grid grid-cols-1 gap-2 rounded-[14px] p-2.5 sm:grid-cols-2 lg:grid-cols-4">
            {DEFAULT_STEPS.map((meta, idx) => {
              const step = stepsById.get(meta.id);
              const state = testing ? 'running' : step?.state ?? 'pending';
              return (
                <div
                  key={meta.id}
                  data-testid={`mcp-step-${meta.id}`}
                  className={cn(
                    'flex items-center gap-2.5 rounded-[10px] px-3 py-2 text-[11.5px] transition-colors',
                    state === 'ok'
                      ? 'bg-emerald-500/10 text-ink-primary dark:bg-emerald-500/12'
                      : state === 'error'
                        ? 'bg-rose-500/10 text-rose-700 dark:text-rose-300'
                        : state === 'running'
                          ? 'bg-brand/10 text-ink-primary'
                          : 'bg-transparent text-ink-muted',
                  )}
                >
                  {state === 'ok' ? (
                    <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-emerald-500/18 text-emerald-600 dark:text-emerald-400">
                      <CheckCircle2 className="h-3.5 w-3.5" />
                    </span>
                  ) : state === 'error' ? (
                    <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-rose-500/18 text-rose-600 dark:text-rose-400">
                      <XCircle className="h-3.5 w-3.5" />
                    </span>
                  ) : state === 'running' ? (
                    <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-brand/18 text-brand">
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    </span>
                  ) : (
                    <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-border-soft bg-white/70 text-[10px] font-semibold text-ink-muted dark:bg-surface/40">
                      {idx + 1}
                    </span>
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-1 font-medium">
                      <span className="truncate">{meta.label}</span>
                      {step && step.durationMs > 0 ? (
                        <span className="tabular-nums-strict shrink-0 font-mono text-[10px] text-ink-muted">
                          {step.durationMs}
                          <span className="opacity-70">ms</span>
                        </span>
                      ) : null}
                    </div>
                    <div className="truncate text-[10.5px] text-ink-muted">
                      {testing ? '等待响应…' : step?.detail ?? '待执行'}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>

          {/* Inline Failure Banner */}
          {probeResult && !probeResult.ok ? (
            <div
              role="alert"
              data-testid="mcp-probe-error"
              className="mt-3 space-y-1.5 rounded-[12px] border border-status-danger/30 bg-rose-50/92 px-3.5 py-3 text-xs text-rose-700 backdrop-blur-md dark:bg-status-danger/15 dark:text-rose-300"
            >
              <div className="flex items-center gap-1.5 font-semibold">
                <XCircle className="h-3.5 w-3.5 shrink-0" />
                <span>
                  连接自检失败
                  {probeResult.errorKind ? `（${ERROR_KIND_LABELS[probeResult.errorKind]}）` : ''}
                </span>
              </div>
              <p className="leading-relaxed">{probeResult.errorMessage}</p>
              {probeResult.stderrSnippet ? (
                <pre className="mt-1 max-h-24 overflow-auto rounded-[8px] border border-status-danger/20 bg-white/80 p-2 font-mono text-[10.5px] text-ink-secondary dark:bg-surface/75">
                  {probeResult.stderrSnippet}
                </pre>
              ) : null}
            </div>
          ) : null}
        </div>
      </section>

      {/* =================================================================
          Layer 2: 4 Lightweight KPI Micro-Cards (Barcode + Dot Matrix)
         ================================================================= */}
      <div
        data-testid={probeResult?.ok ? 'mcp-probe-success-summary' : 'mcp-kpi-row'}
        className="grid grid-cols-2 gap-3.5 lg:grid-cols-4"
      >
        {/* KPI 1: Status + Barcode Equalizer Micro Chart */}
        <div className="mc-mcp-kpi rounded-[16px] border border-hairline bg-surface p-4">
          <div className="flex items-center justify-between text-xs text-ink-muted">
            <span>服务状态</span>
            <ArrowUpRight className="h-3.5 w-3.5 opacity-50" />
          </div>
          <div className="mt-1.5 flex items-baseline gap-2">
            <span className="truncate font-mono text-[18px] font-semibold tracking-tight text-ink-primary">
              {testing
                ? '握手中'
                : probeResult?.ok
                  ? '正常'
                  : probeResult
                    ? '异常'
                    : '待自检'}
            </span>
            {probeResult?.ok ? (
              <span className="inline-flex items-center rounded-full bg-emerald-500/12 px-2 py-0.5 text-[10px] font-semibold text-emerald-700 dark:text-emerald-300">
                ● 在线
              </span>
            ) : null}
          </div>
          {probeResult?.ok ? (
            <div className="sr-only">
              {probeResult.serverInfo?.name} {probeResult.toolCount} 个工具
            </div>
          ) : null}
          <div className="mt-3 flex h-[22px] items-end gap-[3px]" aria-hidden="true">
            {EQ_BAR_HEIGHTS.map((h, i) => (
              <span
                key={i}
                style={{
                  height: `${h}%`,
                  animationDelay: `${(i % 6) * 110}ms`,
                }}
                className={cn(
                  'mc-eq-bar w-[2.5px] flex-1 rounded-full',
                  testing
                    ? 'mc-eq-bar-active bg-brand/75'
                    : probeResult?.ok
                      ? i % 5 === 3
                        ? 'bg-emerald-500'
                        : 'bg-teal-500/45'
                      : probeResult && !probeResult.ok
                        ? i === 6 || i === 10
                          ? 'bg-rose-500'
                          : 'bg-amber-400/50'
                        : 'bg-border-soft',
                )}
              />
            ))}
          </div>
        </div>

        {/* KPI 2: Protocol Version */}
        <div className="mc-mcp-kpi rounded-[16px] border border-hairline bg-surface p-4">
          <div className="flex items-center justify-between text-xs text-ink-muted">
            <span>协议版本</span>
            <ArrowUpRight className="h-3.5 w-3.5 opacity-50" />
          </div>
          <div className="mt-1.5 flex items-baseline gap-1.5">
            <span className="tabular-nums-strict font-mono text-[20px] font-semibold tracking-tight text-ink-primary">
              {protocolVersion}
            </span>
          </div>
          <div className="mt-3 flex items-center gap-1.5">
            <span className="rounded-full bg-brand-soft px-2 py-0.5 font-mono text-[10px] font-semibold text-brand dark:bg-brand/20 dark:text-brand-bright">
              stdio
            </span>
            <span className="truncate font-mono text-[10.5px] text-ink-muted">
              {serverName} v{serverVersion}
            </span>
          </div>
        </div>

        {/* KPI 3: Read-only Tool Count + 8-Dot Matrix */}
        <div className="mc-mcp-kpi rounded-[16px] border border-hairline bg-surface p-4">
          <div className="flex items-center justify-between text-xs text-ink-muted">
            <span>只读工具</span>
            <ArrowUpRight className="h-3.5 w-3.5 opacity-50" />
          </div>
          <div className="mt-1 flex items-baseline gap-1">
            <span className="tabular-nums-strict text-[26px] font-semibold leading-none tracking-tight text-ink-primary">
              {probeResult?.ok ? probeResult.toolCount : '—'}
            </span>
            <span className="text-[12px] font-medium text-ink-muted">
              {probeResult?.ok ? '个工具' : '待读取'}
            </span>
          </div>
          <div className="mt-3 flex items-center gap-1.5" aria-hidden="true">
            {Array.from({ length: 8 }).map((_, i) => {
              const lit = Boolean(probeResult?.ok && i < probeResult.toolCount);
              return (
                <span
                  key={i}
                  className={cn(
                    'h-[7px] w-[7px] rounded-full transition-all',
                    lit
                      ? 'bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.55)]'
                      : testing
                        ? 'animate-pulse bg-brand/45'
                        : 'bg-border-soft',
                  )}
                />
              );
            })}
            <span className="ml-auto text-[10px] text-ink-muted">tools/list</span>
          </div>
        </div>

        {/* KPI 4: Handshake Latency + Mini Proportional Step Bars */}
        <div className="mc-mcp-kpi rounded-[16px] border border-hairline bg-surface p-4">
          <div className="flex items-center justify-between text-xs text-ink-muted">
            <span>握手耗时</span>
            <ArrowUpRight className="h-3.5 w-3.5 opacity-50" />
          </div>
          <div className="mt-1 flex items-baseline gap-1">
            <span className="tabular-nums-strict text-[26px] font-semibold leading-none tracking-tight text-ink-primary">
              {probeResult ? probeResult.durationMs : '—'}
            </span>
            <span className="text-[12px] font-medium text-ink-muted">ms</span>
            {probeResult?.ok ? (
              <span className="ml-auto rounded-full bg-emerald-500/12 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700 dark:text-emerald-300">
                无残留
              </span>
            ) : null}
          </div>
          <div className="mt-3 flex h-[16px] items-end gap-1.5" aria-hidden="true">
            {DEFAULT_STEPS.map((meta) => {
              const step = stepsById.get(meta.id);
              const pct = step
                ? Math.max(24, Math.round((step.durationMs / maxStepMs) * 100))
                : 20;
              return (
                <div
                  key={meta.id}
                  style={{ height: `${pct}%` }}
                  className={cn(
                    'flex-1 rounded-[3px] transition-all',
                    step?.state === 'ok'
                      ? 'bg-gradient-to-t from-brand/75 to-teal-400/80'
                      : step?.state === 'error'
                        ? 'bg-rose-400'
                        : testing
                          ? 'animate-pulse bg-brand/35'
                          : 'bg-border-soft/80',
                  )}
                />
              );
            })}
            {probeResult ? (
              <span className="ml-1 shrink-0 font-mono text-[9.5px] text-ink-muted">
                {formatTime(probeResult.checkedAt)}
              </span>
            ) : null}
          </div>
        </div>
      </div>

      {/* =================================================================
          Layer 3: Bento 2-Column Workspace (Tools 55% | Client Config 45%)
         ================================================================= */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
        {/* Left: 2x4 Read-only Tools Bento Grid (strictly from tools/list) */}
        <section className="rounded-[16px] border border-hairline bg-surface p-5 shadow-soft">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Wrench className="h-4 w-4 text-brand dark:text-brand-hover" />
              <h3 className="text-[14.5px] font-semibold text-ink-primary">只读工具列表</h3>
            </div>
            {probeResult?.ok ? (
              <Badge variant="success" size="sm" shape="pill">
                tools/list 实时 · {probeResult.toolCount} 个
              </Badge>
            ) : (
              <Badge variant="default" size="sm" shape="pill">
                自检后自动枚举
              </Badge>
            )}
          </div>

          {probeResult?.ok && probeResult.tools.length > 0 ? (
            <div
              data-testid="mcp-tools-list"
              className="mt-4 grid grid-cols-1 gap-2.5 sm:grid-cols-2"
            >
              {probeResult.tools.map((tool) => {
                const visual = TOOL_VISUAL_META[tool.name] ?? DEFAULT_TOOL_VISUAL;
                const IconComp = visual.icon;
                const displayTitle = visual.zhTitle || tool.name;
                const displayDesc = visual.zhDesc || tool.description;
                return (
                  <div
                    key={tool.name}
                    data-testid={`mcp-tool-item-${tool.name}`}
                    title={tool.description}
                    className="group relative flex items-start gap-3 rounded-[12px] border border-hairline bg-[#F7F9FC] p-3 transition-all hover:border-brand/30 hover:bg-surface hover:shadow-[0_8px_20px_-10px_rgba(37,99,235,0.18)] dark:bg-subtle/40 dark:hover:bg-subtle/70"
                  >
                    <span
                      className={cn(
                        'inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px] border bg-gradient-to-br shadow-[inset_0_1px_1px_rgba(255,255,255,0.7)]',
                        visual.tileClass,
                      )}
                    >
                      <IconComp className={cn('h-4 w-4', visual.iconClass)} />
                    </span>
                    <div className="min-w-0 flex-1 pr-3">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-[12.5px] font-semibold text-ink-primary">
                          {displayTitle}
                        </span>
                        {visual.zhTitle ? (
                          <code className="rounded bg-surface/90 px-1.5 py-0.5 font-mono text-[10px] text-ink-muted ring-1 ring-hairline dark:bg-subtle">
                            {tool.name}
                          </code>
                        ) : null}
                      </div>
                      <p className="mt-1 line-clamp-2 text-[11px] leading-relaxed text-ink-secondary">
                        {displayDesc}
                      </p>
                    </div>
                    <ArrowUpRight className="absolute right-2.5 top-2.5 h-3 w-3 text-ink-muted/45 transition-colors group-hover:text-brand" />
                  </div>
                );
              })}
            </div>
          ) : (
            <div data-testid="mcp-tools-empty" className="mt-4">
              <div className="grid grid-cols-2 gap-2.5">
                {Array.from({ length: 6 }).map((_, i) => (
                  <div
                    key={i}
                    className={cn(
                      'flex items-center gap-2.5 rounded-[12px] border border-hairline bg-[#F7F9FC] p-3 dark:bg-subtle/35',
                      testing && 'animate-pulse',
                    )}
                  >
                    <span className="h-8 w-8 shrink-0 rounded-[9px] bg-border-soft/55" />
                    <div className="min-w-0 flex-1 space-y-1.5">
                      <div className="h-2.5 w-2/3 rounded bg-border-soft/65" />
                      <div className="h-2 w-full rounded bg-border-soft/45" />
                    </div>
                  </div>
                ))}
              </div>
              <p className="mt-3 text-center text-[11.5px] text-ink-muted">
                点击「测试连接」后通过 <code className="font-mono text-ink-secondary">tools/list</code>{' '}
                实时读取服务端工具（不硬编码）
              </p>
            </div>
          )}
        </section>

        {/* Right: Client Config Card + Security Boundary Pills */}
        <section className="flex flex-col rounded-[16px] border border-hairline bg-surface p-5 shadow-soft">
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
                  className="inline-flex rounded-full bg-[#F1F5F9] p-0.5 dark:bg-subtle"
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
                        'rounded-full px-2.5 py-1 text-[11px] font-medium transition-all',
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
                  className="rounded-full"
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
                  <span>复制</span>
                </Button>
              </div>

              {/* Code Preview Container */}
              <div className="overflow-hidden rounded-[12px] border border-hairline bg-[#0F172A] text-slate-100 shadow-inner dark:border-white/10 dark:bg-[#0B0F17]">
                <div className="flex items-center justify-between border-b border-white/10 px-3 py-1.5 text-[10.5px] text-slate-400">
                  <div className="flex items-center gap-1.5">
                    <span className="h-2 w-2 rounded-full bg-rose-400/70" />
                    <span className="h-2 w-2 rounded-full bg-amber-400/70" />
                    <span className="h-2 w-2 rounded-full bg-emerald-400/70" />
                    <span className="ml-1 truncate font-mono">{currentTabMeta.targetPath}</span>
                  </div>
                </div>
                <pre
                  data-testid="mcp-config-snippet"
                  className="max-h-[196px] overflow-auto p-3 font-mono text-[10.5px] leading-relaxed text-sky-100"
                >
                  {currentSnippet}
                </pre>
              </div>

              {/* Resolved Paths Compact Ledger */}
              <dl className="space-y-1.5 rounded-[12px] border border-hairline bg-[#F7F9FC] px-3 py-2.5 text-[11px] dark:bg-subtle/40">
                <div className="flex items-center justify-between gap-2">
                  <dt className="shrink-0 text-ink-muted">启动命令</dt>
                  <dd className="flex min-w-0 items-center gap-1.5">
                    <code
                      data-testid="mcp-command-value"
                      className="truncate font-mono text-[10.5px] text-ink-primary"
                    >
                      {configInfo.args.length > 0
                        ? `${configInfo.command} ${configInfo.args.join(' ')}`
                        : configInfo.command}
                    </code>
                    <button
                      type="button"
                      data-testid="mcp-copy-command-btn"
                      onClick={() =>
                        void handleCopy(
                          'command',
                          configInfo.args.length > 0
                            ? `${configInfo.command} ${configInfo.args.join(' ')}`
                            : configInfo.command,
                          '启动命令',
                        )
                      }
                      className="inline-flex shrink-0 items-center rounded p-1 text-brand hover:bg-brand-soft"
                      title="复制启动命令"
                    >
                      {copiedKey === 'command' ? (
                        <Check className="h-3 w-3 text-emerald-600" />
                      ) : (
                        <Copy className="h-3 w-3" />
                      )}
                    </button>
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-2">
                  <dt className="shrink-0 text-ink-muted">数据目录</dt>
                  <dd className="truncate font-mono text-[10.5px] text-ink-secondary">
                    {configInfo.dataDir}
                  </dd>
                </div>
              </dl>
            </div>
          ) : (
            <div className="mt-4 flex flex-1 items-center justify-center rounded-[12px] border border-dashed border-border-soft bg-[#F7F9FC] p-5 text-center text-xs text-ink-muted dark:bg-subtle/35">
              {hasMcpBridge
                ? '正在探测本机 MCP 启动路径…'
                : '请在 Electron 桌面端内查看实际解析的启动命令与配置片段。'}
            </div>
          )}

          {/* Compact Read-Only Security Boundary Pills */}
          <div className="mt-4 border-t border-hairline pt-3">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/10 px-2 py-0.5 text-[10.5px] font-medium text-emerald-700 dark:text-emerald-300">
                <ShieldCheck className="h-3 w-3" />
                mode=ro 只读
              </span>
              <span className="inline-flex items-center gap-1 rounded-full bg-subtle px-2 py-0.5 text-[10.5px] font-medium text-ink-secondary">
                <Lock className="h-3 w-3" />
                零端口监听
              </span>
              <span className="rounded-full bg-subtle px-2 py-0.5 text-[10.5px] font-medium text-ink-secondary">
                无需 Token
              </span>
              <span className="rounded-full bg-subtle px-2 py-0.5 text-[10.5px] font-medium text-ink-secondary">
                仅本地 BM25
              </span>
              <span className="rounded-full bg-subtle px-2 py-0.5 text-[10.5px] font-medium text-ink-secondary">
                禁曝解释/声纹/密钥
              </span>
            </div>
            <div className="mt-2 truncate font-mono text-[10px] text-ink-muted">
              指南：{MCP_DOCS_PATH}
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
