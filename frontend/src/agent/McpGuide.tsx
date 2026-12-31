/**
 * Read-only MCP permission boundary & external disclosure guide for Wave 32 (`M32-INT-001`).
 *
 * Strictly enforces `planning/ccr/CCR-040/HANDOFF_DRAFT_AND_MCP.md §3.2`:
 * - Pure React read-only presentation component: zero IPC bridge calls, zero network calls,
 *   zero storage writes, zero clipboard writes, zero Node/Electron imports.
 * - Separately counts and presents the 3 independent boundaries:
 *   1) Default read-only MCP (`8` tools, `mode=ro` + `PRAGMA query_only=ON`)
 *   2) Explicit review prompts (`2` prompts: `prepare_meeting`, `trace_requirement`,
 *      `review_mcp --enable-review`, never in `tools/list`)
 *   3) Current manual handoff text (`1` manual clipboard copy, strictly independent from MCP)
 * - No active MCP launch/restart switches or client config write actions.
 * - Honestly surfaces unavailable/unconfigured/unverified states without blocking manual copy
 *   and never substitutes static documentation for live stdio protocol verification.
 */

import type { FC } from 'react';

export interface McpGuideProps {
  readonly darkMode?: boolean;
  readonly clientConfigured?: boolean;
  readonly mcpAvailable?: boolean;
  readonly reviewPromptsEnabled?: boolean;
  readonly copyPermitted?: boolean;
}

export interface McpToolBoundaryItem {
  readonly name: string;
  readonly label: string;
  readonly scope: string;
}

export interface McpPromptBoundaryItem {
  readonly name: string;
  readonly label: string;
  readonly scope: string;
}

export const MCP_DEFAULT_READONLY_TOOLS: readonly McpToolBoundaryItem[] = [
  { name: 'list_meetings', label: '会议列表', scope: '按时间倒序返回标题、状态与条数统计' },
  { name: 'get_meeting', label: '会议详情', scope: '单场会议元数据与参会说话人列表' },
  { name: 'get_transcript', label: '逐句转写', scope: '分页读取转写，每页最多 200 句、单条 ≤ 4,000 字符' },
  { name: 'get_summary', label: '会后纪要', scope: '单场 Markdown 纪要，单条 ≤ 4,000 字符' },
  { name: 'search_meetings', label: '跨会议搜索', scope: '历史转写关键词检索与片段摘录' },
  { name: 'search_kb', label: '知识库检索', scope: '仅本机 BM25 关键词检索（is_mock: true），不联网、不调向量' },
  { name: 'list_terms', label: '术语表', scope: '列出已启用知识库的专有名词与释义' },
  { name: 'get_usage', label: '本机用量', scope: '本地用量汇总（总量、服务商模型与按日统计）' },
] as const;

export const MCP_EXPLICIT_REVIEW_PROMPTS: readonly McpPromptBoundaryItem[] = [
  {
    name: 'prepare_meeting',
    label: '会前准备',
    scope: '仅查最近 20 条或指定 1..8 场已结束 live 非模拟会议；默认仅给出处，120s 预览确认后提供摘录',
  },
  {
    name: 'trace_requirement',
    label: '跨会议追踪需求',
    scope: '按会议时间对照历次表述；少于两场明确说明无法跨会对照；绝不进入默认 tools/list',
  },
] as const;

export const MCP_BOUNDARY_COUNTS = {
  defaultTools: MCP_DEFAULT_READONLY_TOOLS.length,
  reviewPrompts: MCP_EXPLICIT_REVIEW_PROMPTS.length,
  manualHandoffItems: 1,
} as const;

export const MCP_INDEPENDENCE_STATEMENT =
  '打开或配置外部 MCP 客户端不等于同意复制交接文字，批准复制交接文字也不配置或授权 MCP 客户端。';

function resolveMcpAvailabilityMeta(mcpAvailable: boolean | undefined): {
  badge: string;
  detail: string;
  tone: 'ok' | 'warn' | 'muted';
} {
  if (mcpAvailable === true) {
    return {
      badge: '本机 MCP 可用（外部按需拉起）',
      detail: '本机只读 MCP 入口可用，仅由外部客户端按需通过 stdio 拉起；本面板不提供自动启动或重启开关。',
      tone: 'ok',
    };
  }
  if (mcpAvailable === false) {
    return {
      badge: '本机 MCP 未就绪 / 不可用',
      detail:
        '当前未检测到可用的本地 MCP 服务进程，且本面板不提供主动启动/重启 MCP 或写入配置开关；该状态不影响手动编辑、逐字预览与复制本次交接文本。',
      tone: 'warn',
    };
  }
  return {
    badge: '本机 MCP 状态未探测',
    detail: '本静态说明组件不自动探测、启动或重启本地 MCP 进程；无论 MCP 是否运行，均不影响手动交接文本预览与复制。',
    tone: 'muted',
  };
}

function resolveClientConfigMeta(clientConfigured: boolean | undefined): {
  badge: string;
  detail: string;
  tone: 'ok' | 'warn' | 'muted';
} {
  if (clientConfigured === true) {
    return {
      badge: '外部客户端已配置',
      detail:
        '外部 MCP 客户端已配置本地只读接入。请注意：已配置外部客户端不等于同意复制本次交接文字，也不代表全局内容读取已受保护。',
      tone: 'ok',
    };
  }
  if (clientConfigured === false) {
    return {
      badge: '外部客户端未配置',
      detail:
        '尚未配置外部 MCP 客户端（如 Claude Desktop / Cursor / Codex），本界面也不会自动写入任何客户端配置文件；无 MCP 客户端时仍可独立完成本次手动交接复制。',
      tone: 'warn',
    };
  }
  return {
    badge: '外部客户端配置未声明',
    detail: '本组件不读写外部客户端配置文件（如 claude_desktop_config.json / mcp.json），不影响本次手动交接文本预览与复制。',
    tone: 'muted',
  };
}

function resolveReviewPromptsMeta(reviewPromptsEnabled: boolean | undefined): {
  badge: string;
  detail: string;
  tone: 'ok' | 'warn';
} {
  if (reviewPromptsEnabled === true) {
    return {
      badge: '已声明启用评审构建（仍须协议验证）',
      detail:
        '已声明以显式参数 review_mcp --enable-review 启用 2 条评审提示（不入 tools/list）。静态说明本身不代替真实 stdio initialize / prompts/list / prompts/get 协议握手验证。',
      tone: 'ok',
    };
  }
  if (reviewPromptsEnabled === false) {
    return {
      badge: '评审提示未启用 / 未配置评审构建',
      detail:
        '当前未启用或未配置评审提示构建（未以 --enable-review 启动 review_mcp）。未启用时调用 prompts/list 与 prompts/get 返回 -32601（method not found）；本说明不代替真实协议验证。',
      tone: 'warn',
    };
  }
  return {
    badge: '评审提示未声明（按未启用/未验证对待）',
    detail:
      '未传入评审构建状态，默认按评审提示未启用且未通过协议验证展示；仅显式参数 --enable-review 方可开放且不进入 tools/list，静态说明不代替协议验证。',
    tone: 'warn',
  };
}

function resolveCopyPermissionMeta(copyPermitted: boolean | undefined): {
  badge: string;
  detail: string;
  tone: 'ok' | 'muted';
} {
  if (copyPermitted === true) {
    return {
      badge: '本次手动复制已获许可（仅限剪贴板）',
      detail:
        '当前逐字预览已取得本次一次性复制许可，仅在您确认后写入本机剪贴板 1 次，不会配置、启动或授权任何 MCP 客户端。',
      tone: 'ok',
    };
  }
  if (copyPermitted === false) {
    return {
      badge: '本次手动复制未批准',
      detail:
        '当前尚未批准复制本次交接文字。即使外部 MCP 客户端已配置或正在运行，也不会自动复制或外发任何交接文本。',
      tone: 'muted',
    };
  }
  return {
    badge: '手动复制权限独立待定',
    detail:
      '本次交接文本仅支持在逐字预览后由人工手动触发单次剪贴板复制，权限与外部 MCP 客户端完全隔离。',
    tone: 'muted',
  };
}

function badgeClass(tone: 'ok' | 'warn' | 'muted', darkMode: boolean): string {
  if (tone === 'ok') {
    return darkMode
      ? 'border-emerald-700 bg-emerald-950/60 text-emerald-200'
      : 'border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-200';
  }
  if (tone === 'warn') {
    return darkMode
      ? 'border-amber-700 bg-amber-950/60 text-amber-200'
      : 'border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-700 dark:bg-amber-950/60 dark:text-amber-200';
  }
  return darkMode
    ? 'border-slate-600 bg-slate-800 text-slate-200'
    : 'border-slate-300 bg-slate-100 text-slate-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-200';
}

export const McpGuide: FC<McpGuideProps> = ({
  darkMode = false,
  clientConfigured,
  mcpAvailable,
  reviewPromptsEnabled,
  copyPermitted,
}) => {
  const mcpMeta = resolveMcpAvailabilityMeta(mcpAvailable);
  const clientMeta = resolveClientConfigMeta(clientConfigured);
  const reviewMeta = resolveReviewPromptsMeta(reviewPromptsEnabled);
  const copyMeta = resolveCopyPermissionMeta(copyPermitted);

  const rootCls = darkMode
    ? 'bg-slate-950 text-slate-100 border-slate-700'
    : 'bg-white text-slate-900 border-slate-200 dark:bg-slate-950 dark:text-slate-100 dark:border-slate-700';

  const cardCls = darkMode
    ? 'bg-slate-900 border-slate-700 text-slate-100'
    : 'bg-slate-50 border-slate-200 text-slate-900 dark:bg-slate-900 dark:border-slate-700 dark:text-slate-100';

  const subCardCls = darkMode
    ? 'bg-slate-950/70 border-slate-800 text-slate-200'
    : 'bg-white border-slate-200 text-slate-800 dark:bg-slate-950/70 dark:border-slate-800 dark:text-slate-200';

  const mutedCls = darkMode ? 'text-slate-400' : 'text-slate-600 dark:text-slate-400';

  const codeCls = darkMode
    ? 'rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[11px] text-sky-200'
    : 'rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-800 dark:bg-slate-800 dark:text-sky-200';

  const riskBoxCls = darkMode
    ? 'border-rose-700 bg-rose-950/50 text-rose-100'
    : 'border-rose-300 bg-rose-50 text-rose-950 dark:border-rose-700 dark:bg-rose-950/50 dark:text-rose-100';

  const independenceCls = darkMode
    ? 'border-indigo-700 bg-indigo-950/50 text-indigo-100'
    : 'border-indigo-200 bg-indigo-50 text-indigo-950 dark:border-indigo-700 dark:bg-indigo-950/50 dark:text-indigo-100';

  return (
    <section
      aria-label="本地只读 MCP 权限边界与外部披露说明"
      data-testid="w32-mcp-guide"
      data-dark-mode={darkMode ? 'true' : 'false'}
      data-client-configured={clientConfigured === undefined ? 'unset' : String(clientConfigured)}
      data-mcp-available={mcpAvailable === undefined ? 'unset' : String(mcpAvailable)}
      data-review-prompts-enabled={reviewPromptsEnabled === undefined ? 'unset' : String(reviewPromptsEnabled)}
      data-copy-permitted={copyPermitted === undefined ? 'unset' : String(copyPermitted)}
      className={`rounded-lg border p-4 space-y-4 ${rootCls}`}
    >
      {/* Header */}
      <header className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-200 pb-3 dark:border-slate-700">
        <div className="space-y-1">
          <h3 className="text-sm font-semibold">
            只读 MCP 边界说明与外部披露告知（静态只读参考）
          </h3>
          <p className={`text-xs ${mutedCls}`}>
            零后台拉起 MCP、零自动修改客户端配置、零网络与持久化调用；仅提供三类独立边界的只读对照说明。
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <span
            data-testid="mcp-guide-badge-availability"
            className={`inline-flex items-center rounded border px-2 py-0.5 text-[11px] font-medium ${badgeClass(mcpMeta.tone, darkMode)}`}
          >
            {mcpMeta.badge}
          </span>
          <span
            data-testid="mcp-guide-badge-client"
            className={`inline-flex items-center rounded border px-2 py-0.5 text-[11px] font-medium ${badgeClass(clientMeta.tone, darkMode)}`}
          >
            {clientMeta.badge}
          </span>
        </div>
      </header>

      {/* Independence Rule Banner */}
      <div
        role="note"
        data-testid="mcp-guide-independence-rule"
        className={`rounded-md border px-3 py-2.5 text-xs space-y-1 ${independenceCls}`}
      >
        <p className="font-semibold">{MCP_INDEPENDENCE_STATEMENT}</p>
        <p className="opacity-90">
          默认 MCP 工具、显式评审提示与本次手动交接复制三者权限与数据范围彼此隔离，互不授权、互不触发。
        </p>
      </div>

      {/* Independent Boundary Counts Overview */}
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3" data-testid="mcp-guide-boundary-counts">
        <div className={`rounded-md border p-3 space-y-1 ${cardCls}`}>
          <div className={`text-[11px] font-medium ${mutedCls}`}>边界一 · 默认只读 MCP</div>
          <div className="text-base font-bold" data-testid="mcp-guide-count-tools">
            {MCP_BOUNDARY_COUNTS.defaultTools} 个只读工具
          </div>
          <div className={`text-[11px] ${mutedCls}`}>
            <code>app.mcp_server</code> · <code>mode=ro</code> · <code>PRAGMA query_only=ON</code>
          </div>
        </div>

        <div className={`rounded-md border p-3 space-y-1 ${cardCls}`}>
          <div className={`text-[11px] font-medium ${mutedCls}`}>边界二 · 显式评审提示</div>
          <div className="text-base font-bold" data-testid="mcp-guide-count-prompts">
            {MCP_BOUNDARY_COUNTS.reviewPrompts} 条显式提示
          </div>
          <div className={`text-[11px] ${mutedCls}`}>
            <code>review_mcp --enable-review</code> · 绝不入 <code>tools/list</code>
          </div>
        </div>

        <div className={`rounded-md border p-3 space-y-1 ${cardCls}`}>
          <div className={`text-[11px] font-medium ${mutedCls}`}>边界三 · 本次手动交接文本</div>
          <div className="text-base font-bold" data-testid="mcp-guide-count-handoff">
            {MCP_BOUNDARY_COUNTS.manualHandoffItems} 份纯剪贴板复制
          </div>
          <div className={`text-[11px] ${mutedCls}`}>
            人工逐字预览确认后手动复制 · 零 MCP 配置/启动依赖
          </div>
        </div>
      </div>

      {/* Boundary 1: Default MCP (8 read-only tools) */}
      <article
        data-testid="mcp-guide-boundary-default"
        className={`rounded-md border p-3.5 space-y-2.5 ${cardCls}`}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-xs font-semibold">
            1. 默认 MCP（8 个只读工具）
          </h4>
          <span className={`inline-flex items-center rounded border px-2 py-0.5 text-[11px] font-medium ${badgeClass('muted', darkMode)}`}>
            默认 tools/list 严格 8 工具
          </span>
        </div>

        <p className={`text-xs leading-relaxed ${mutedCls}`}>
          通过独立 stdio 进程（<code className={codeCls}>python -m app.mcp_server</code> 或{' '}
          <code className={codeCls}>meeting-copilot-mcp.cmd</code>）按{' '}
          <code className={codeCls}>mode=ro</code> 与 <code className={codeCls}>PRAGMA query_only=ON</code>{' '}
          只读打开 <code className={codeCls}>MC_DATA_DIR/meeting_copilot.db</code>。无网络端口、无需{' '}
          <code className={codeCls}>MC_AUTH_TOKEN</code>、默认不启用第 9 工具{' '}
          <code className={codeCls}>list_action_items</code>，且严禁暴露{' '}
          <code className={codeCls}>explanations</code> / <code className={codeCls}>meeting_qas</code> /{' '}
          <code className={codeCls}>utterance_voiceprints</code> / <code className={codeCls}>app_settings</code>{' '}
          原文、密钥或原始音频路径；单条输出截断于 4,000 字符。
        </p>

        <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2" aria-label="默认 8 个只读 MCP 工具清单">
          {MCP_DEFAULT_READONLY_TOOLS.map((tool, index) => (
            <li
              key={tool.name}
              data-testid={`mcp-guide-tool-${tool.name}`}
              className={`rounded border px-2.5 py-2 text-xs space-y-0.5 ${subCardCls}`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold">
                  {index + 1}. {tool.label}
                </span>
                <code className={codeCls}>{tool.name}</code>
              </div>
              <p className={`text-[11px] ${mutedCls}`}>{tool.scope}</p>
            </li>
          ))}
        </ul>
      </article>

      {/* Boundary 2: Explicit Review Prompts (2 prompts) */}
      <article
        data-testid="mcp-guide-boundary-prompts"
        className={`rounded-md border p-3.5 space-y-2.5 ${cardCls}`}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-xs font-semibold">
            2. 显式评审提示（2 条提示：prepare_meeting、trace_requirement，review_mcp --enable-review）
          </h4>
          <span
            data-testid="mcp-guide-review-status"
            className={`inline-flex items-center rounded border px-2 py-0.5 text-[11px] font-medium ${badgeClass(reviewMeta.tone, darkMode)}`}
          >
            {reviewMeta.badge}
          </span>
        </div>

        <p className="text-xs leading-relaxed" data-testid="mcp-guide-review-detail">
          {reviewMeta.detail}
        </p>

        <p className={`text-xs leading-relaxed ${mutedCls}`}>
          显式入口为 <code className={codeCls}>python -m app.review_mcp --enable-review</code>（或{' '}
          <code className={codeCls}>meeting-copilot-backend.exe --mcp --enable-review</code>），仅读取环境变量{' '}
          <code className={codeCls}>MC_DATA_DIR</code>（不接受 <code className={codeCls}>--db</code> 参数）。这两条提示
          <strong>绝不进入默认 tools/list</strong>（<code className={codeCls}>tools/list</code> 仍严格仅含上述 8 个只读工具）；
          <code className={codeCls}>prompts/get</code> 默认仅返回已结束 live 会议的非模拟纪要出处，仅在明确选定 1..8 场会议且签发{' '}
          120s 有效 <code className={codeCls}>preview_id</code> 并经本机确认后提供摘录，且完整 JSON-RPC 响应严格 ≤ 4,000 字符。
        </p>

        <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2" aria-label="显式评审提示清单">
          {MCP_EXPLICIT_REVIEW_PROMPTS.map((prompt, index) => (
            <li
              key={prompt.name}
              data-testid={`mcp-guide-prompt-${prompt.name}`}
              className={`rounded border px-2.5 py-2 text-xs space-y-0.5 ${subCardCls}`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold">
                  {index + 1}. {prompt.label}
                </span>
                <code className={codeCls}>{prompt.name}</code>
              </div>
              <p className={`text-[11px] ${mutedCls}`}>{prompt.scope}</p>
            </li>
          ))}
        </ul>
      </article>

      {/* Boundary 3: Manual Handoff Text (Pure Clipboard Copy) */}
      <article
        data-testid="mcp-guide-boundary-handoff"
        className={`rounded-md border p-3.5 space-y-2 ${cardCls}`}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-xs font-semibold">
            3. 本次手动交接文本（纯剪贴板复制）
          </h4>
          <span
            data-testid="mcp-guide-copy-status"
            className={`inline-flex items-center rounded border px-2 py-0.5 text-[11px] font-medium ${badgeClass(copyMeta.tone, darkMode)}`}
          >
            {copyMeta.badge}
          </span>
        </div>
        <p className="text-xs leading-relaxed" data-testid="mcp-guide-copy-detail">
          {copyMeta.detail}
        </p>
        <p className={`text-xs leading-relaxed ${mutedCls}`}>
          手动复制仅作用于当前逐字预览的 1 份去标识化纯文本交接草稿；不拉起或重启 MCP 进程，不写入外部客户端配置文件，也不赋予外部客户端读取本地数据库的额外权限。
        </p>
      </article>

      {/* Availability & Client Config Honest Disclosure (No switches / no auto-config) */}
      <div
        data-testid="mcp-guide-client-availability"
        className={`rounded-md border p-3.5 space-y-2 text-xs ${cardCls}`}
      >
        <h4 className="font-semibold">本机连接与客户端配置现状（无自动启动或写入开关）</h4>
        <div className="space-y-1.5">
          <p data-testid="mcp-guide-availability-detail">
            <strong>MCP 服务状态：</strong>
            {mcpMeta.detail}
          </p>
          <p data-testid="mcp-guide-client-detail">
            <strong>外部客户端状态：</strong>
            {clientMeta.detail}
          </p>
        </div>
        <div
          data-testid="mcp-guide-cli-ref"
          className={`rounded border p-2.5 font-mono text-[11px] leading-relaxed ${subCardCls}`}
        >
          <div># 默认 8 工具只读 MCP（需由外部客户端经 stdio 拉起，配置 MC_DATA_DIR）</div>
          <div>python -X utf8 -m app.mcp_server</div>
          <div className="mt-1"># 显式评审提示（含 prepare_meeting / trace_requirement，仅认 MC_DATA_DIR）</div>
          <div>python -X utf8 -m app.review_mcp --enable-review</div>
          <div className="mt-1"># 配置参考文档：docs/09-deployment/02-本地只读MCP-Server配置指南-v1.0.md</div>
        </div>
      </div>

      {/* External Disclosure Risk Warning */}
      <aside
        role="alert"
        aria-label="外部披露与信任边界风险告知"
        data-testid="mcp-guide-risk-disclosure"
        className={`rounded-md border p-3.5 space-y-1.5 text-xs ${riskBoxCls}`}
      >
        <h4 className="font-semibold">外部披露风险告知（配置或复制前必读）</h4>
        <ul className="list-disc space-y-1 pl-4 leading-relaxed">
          <li>
            <strong>历史内容暴露范围：</strong>
            只读 MCP 虽不暴露解释卡片、追问记录、声纹与密钥，但仍可能向外部客户端暴露被允许读取的历史会议纪要、逐句转写或知识库摘录；原 8 个工具具有独立只读权限，不得推断全局读取已受保护。
          </li>
          <li>
            <strong>外部云端转发与费用：</strong>
            外部 MCP 客户端可能将读取到的会议内容或您粘贴的交接文本转发至云端服务并留存会话历史，由此可能产生外部模型费用。
          </li>
          <li>
            <strong>已读取或已复制内容无法撤回：</strong>
            外部客户端一旦读走数据副本，或您通过剪贴板向外部应用粘贴内容，已读取或已复制内容均无法撤回；系统剪贴板亦可能被其他应用读取或同步。
          </li>
          <li>
            <strong>说明边界声明：</strong>
            本组件仅为静态只读说明，不代替真实 stdio 协议握手验证，也不提供任何启动、重启 MCP 或写入客户端配置的功能。
          </li>
        </ul>
      </aside>
    </section>
  );
};
