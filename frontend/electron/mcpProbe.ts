import { spawn, type ChildProcess, type SpawnOptions } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { sanitizeLogSnippet } from './backendManager';

export type McpLaunchMode = 'packaged' | 'development';

export type McpProbeErrorKind =
  | 'launcher_not_found'
  | 'db_not_found'
  | 'db_unreadable'
  | 'unsafe_path'
  | 'spawn_failed'
  | 'handshake_timeout'
  | 'protocol_error'
  | 'process_exited';

export type McpProbeStepId = 'spawn' | 'initialize' | 'tools_list' | 'close';

export type McpProbeStepState = 'ok' | 'error' | 'skipped';

export interface McpProbeStepResult {
  id: McpProbeStepId;
  label: string;
  state: McpProbeStepState;
  durationMs: number;
  detail?: string;
}

export interface McpToolInfo {
  name: string;
  description: string;
  inputSchema?: Record<string, unknown>;
}

export interface McpServerMeta {
  name: string;
  version: string;
  protocolVersion: string;
}

export interface McpConfigSnippets {
  claudeDesktop: string;
  cursor: string;
  deepseekHarness: string;
}

export interface McpConfigInfo {
  mode: McpLaunchMode;
  command: string;
  args: string[];
  cwd: string;
  dataDir: string;
  dbPath: string;
  dbExists: boolean;
  dbReadable: boolean;
  launcherPath: string;
  launcherExists: boolean;
  docsPath: string;
  serverMeta: McpServerMeta;
  configSnippets: McpConfigSnippets;
}

export interface McpProbeResult {
  ok: boolean;
  checkedAt: number;
  durationMs: number;
  mode: McpLaunchMode;
  command: string;
  dbPath: string;
  serverInfo?: {
    name: string;
    version: string;
  };
  protocolVersion?: string;
  tools: McpToolInfo[];
  toolCount: number;
  errorKind?: McpProbeErrorKind;
  errorMessage?: string;
  stderrSnippet?: string;
  steps: McpProbeStepResult[];
}

export type McpSpawnLike = (
  command: string,
  args: readonly string[],
  options: SpawnOptions,
) => ChildProcess;

export interface ResolveMcpConfigOptions {
  isPackaged: boolean;
  resourcesPath: string;
  dataDir: string;
  pythonBin?: string;
  backendCwd?: string;
  baseDir?: string;
  env?: NodeJS.ProcessEnv;
  existsSyncFn?: (target: string) => boolean;
  accessSyncFn?: (target: string, mode?: number) => void;
  platform?: NodeJS.Platform;
}

export interface RunMcpSelfCheckOptions extends ResolveMcpConfigOptions {
  timeoutMs?: number;
  spawnFn?: McpSpawnLike;
  overrideLauncherPath?: string;
  overrideDbPath?: string;
  nowFn?: () => number;
}

export const MCP_SERVER_META: McpServerMeta = {
  name: 'meeting-copilot-mcp',
  version: '1.0.0',
  protocolVersion: '2025-06-18',
};

export const MCP_DOCS_REL_PATH = 'docs/09-deployment/02-本地只读MCP-Server配置指南-v1.0.md';
export const DEFAULT_MCP_PROBE_TIMEOUT_MS = 8_000;
const MAX_STDERR_CHARS = 800;
const CMD_UNSAFE_CHARS_RE = /["\r\n&|^%<>!]/;

function checkDbReadable(
  dbPath: string,
  existsSyncFn: (target: string) => boolean,
  accessSyncFn: (target: string, mode?: number) => void,
): { exists: boolean; readable: boolean } {
  if (!existsSyncFn(dbPath)) {
    return { exists: false, readable: false };
  }
  try {
    accessSyncFn(dbPath, fs.constants.R_OK);
    return { exists: true, readable: true };
  } catch {
    return { exists: true, readable: false };
  }
}

function escapeYamlSingleQuoted(value: string): string {
  return value.replace(/'/g, "''");
}

function buildConfigSnippets(params: {
  mode: McpLaunchMode;
  command: string;
  args: string[];
  dataDir: string;
}): McpConfigSnippets {
  const jsonServer = {
    mcpServers: {
      'meeting-copilot': {
        command: params.command,
        args: params.args,
        env: {
          MC_DATA_DIR: params.dataDir,
        },
      },
    },
  };
  const jsonText = JSON.stringify(jsonServer, null, 2);

  const yamlArgs =
    params.args.length === 0
      ? '        args: []'
      : `        args:\n${params.args.map((a) => `          - '${escapeYamlSingleQuoted(a)}'`).join('\n')}`;

  const deepseekHarness = [
    '- insert:',
    '    - id: mcp-meeting-copilot',
    "      name: '@deepseek-ai/dsh-mcp-client'",
    '      config:',
    '        serverName: meeting-copilot',
    '        transport: stdio',
    `        command: '${escapeYamlSingleQuoted(params.command)}'`,
    yamlArgs,
    '        env:',
    `          MC_DATA_DIR: '${escapeYamlSingleQuoted(params.dataDir)}'`,
  ].join('\n');

  return {
    claudeDesktop: jsonText,
    cursor: jsonText,
    deepseekHarness,
  };
}

/**
 * Resolves the exact MCP launch configuration matching electron-builder.yml (packaged)
 * or source layout (development). Never hardcodes installation guesses.
 */
export function resolveMcpConfigInfo(options: ResolveMcpConfigOptions): McpConfigInfo {
  const env = options.env ?? process.env;
  const baseDir = options.baseDir ?? __dirname;
  const existsSyncFn = options.existsSyncFn ?? fs.existsSync;
  const accessSyncFn = options.accessSyncFn ?? fs.accessSync;

  const dataDir = options.dataDir;
  const dbPath = path.join(dataDir, 'meeting_copilot.db');
  const dbStatus = checkDbReadable(dbPath, existsSyncFn, accessSyncFn);

  // electron-builder.yml puts meeting-copilot-mcp.cmd into extraResources → resources/meeting-copilot-mcp.cmd
  const packagedLauncherPath = path.join(options.resourcesPath, 'meeting-copilot-mcp.cmd');
  const repoRoot = path.resolve(baseDir, '..', '..');
  const devLauncherPath = path.join(repoRoot, 'scripts', 'acceptance', 'meeting-copilot-mcp.cmd');
  const devBackendCwd =
    options.backendCwd?.trim() || env.MC_BACKEND_CWD?.trim() || path.join(repoRoot, 'backend');
  const pythonBin = options.pythonBin?.trim() || env.MC_PYTHON_BIN?.trim() || 'python';

  const usePackaged = options.isPackaged || existsSyncFn(packagedLauncherPath);
  if (usePackaged) {
    const launcherExists = existsSyncFn(packagedLauncherPath);
    const command = packagedLauncherPath;
    const args: string[] = [];
    return {
      mode: 'packaged',
      command,
      args,
      cwd: options.resourcesPath,
      dataDir,
      dbPath,
      dbExists: dbStatus.exists,
      dbReadable: dbStatus.readable,
      launcherPath: packagedLauncherPath,
      launcherExists,
      docsPath: MCP_DOCS_REL_PATH,
      serverMeta: { ...MCP_SERVER_META },
      configSnippets: buildConfigSnippets({
        mode: 'packaged',
        command,
        args,
        dataDir,
      }),
    };
  }

  const devLauncherExists = existsSyncFn(devLauncherPath);
  const command = pythonBin;
  const args = ['-m', 'app.mcp_server'];
  return {
    mode: 'development',
    command,
    args,
    cwd: devBackendCwd,
    dataDir,
    dbPath,
    dbExists: dbStatus.exists,
    dbReadable: dbStatus.readable,
    launcherPath: devLauncherPath,
    launcherExists: devLauncherExists,
    docsPath: MCP_DOCS_REL_PATH,
    serverMeta: { ...MCP_SERVER_META },
    configSnippets: buildConfigSnippets({
      mode: 'development',
      command,
      args,
      dataDir,
    }),
  };
}

function terminateChildTree(
  proc: ChildProcess | null,
  spawnFn: McpSpawnLike,
  platform: NodeJS.Platform,
): Promise<void> {
  if (!proc || proc.exitCode !== null || proc.killed) {
    return Promise.resolve();
  }
  return new Promise<void>((resolve) => {
    let settled = false;
    const done = () => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        resolve();
      }
    };

    proc.once('exit', done);
    proc.once('close', done);

    try {
      proc.stdin?.end();
    } catch {
      // ignore
    }

    const timer = setTimeout(() => {
      if (proc.exitCode === null) {
        if (platform === 'win32' && proc.pid) {
          try {
            const killer = spawnFn('taskkill', ['/pid', String(proc.pid), '/T', '/F'], {
              stdio: 'ignore',
              windowsHide: true,
            });
            killer.once('exit', done);
            killer.once('error', done);
            return;
          } catch {
            // fallback to SIGKILL
          }
        }
        try {
          proc.kill('SIGKILL');
        } catch {
          // ignore
        }
      }
      done();
    }, 1200);
  });
}

function safeStderr(chunks: string[]): string | undefined {
  const joined = chunks.join('').trim();
  if (!joined) {
    return undefined;
  }
  return sanitizeLogSnippet(joined.slice(0, MAX_STDERR_CHARS), '');
}

function makeFailure(params: {
  checkedAt: number;
  startedAt: number;
  mode: McpLaunchMode;
  command: string;
  dbPath: string;
  errorKind: McpProbeErrorKind;
  errorMessage: string;
  stderrSnippet?: string;
  steps: McpProbeStepResult[];
}): McpProbeResult {
  return {
    ok: false,
    checkedAt: params.checkedAt,
    durationMs: Math.max(0, params.checkedAt - params.startedAt),
    mode: params.mode,
    command: params.command,
    dbPath: params.dbPath,
    tools: [],
    toolCount: 0,
    errorKind: params.errorKind,
    errorMessage: params.errorMessage,
    stderrSnippet: params.stderrSnippet,
    steps: params.steps,
  };
}

/**
 * Spawns one short-lived stdio MCP server process exactly like an external agent,
 * performs `initialize` + `tools/list`, then shuts the subprocess down cleanly.
 */
export async function runMcpSelfCheck(options: RunMcpSelfCheckOptions): Promise<McpProbeResult> {
  const nowFn = options.nowFn ?? (() => Date.now());
  const startedAt = nowFn();
  const platform = options.platform ?? process.platform;
  const spawnFn = options.spawnFn ?? spawn;
  const existsSyncFn = options.existsSyncFn ?? fs.existsSync;
  const accessSyncFn = options.accessSyncFn ?? fs.accessSync;
  const timeoutMs = Math.max(500, options.timeoutMs ?? DEFAULT_MCP_PROBE_TIMEOUT_MS);

  const info = resolveMcpConfigInfo(options);
  const effectiveDbPath = options.overrideDbPath?.trim() || info.dbPath;
  const effectiveLauncher = options.overrideLauncherPath?.trim() || info.launcherPath;
  const useCmdLauncher =
    Boolean(options.overrideLauncherPath?.trim()) || info.mode === 'packaged';

  const commandLabel = useCmdLauncher
    ? effectiveLauncher
    : `${info.command} ${info.args.join(' ')}`.trim();

  const steps: McpProbeStepResult[] = [];

  // 1) Pre-flight checks (launcher & read-only DB)
  if (useCmdLauncher && !existsSyncFn(effectiveLauncher)) {
    steps.push({
      id: 'spawn',
      label: '启动 MCP 子进程',
      state: 'error',
      durationMs: Math.max(0, nowFn() - startedAt),
      detail: `未找到启动器：${effectiveLauncher}`,
    });
    return makeFailure({
      checkedAt: nowFn(),
      startedAt,
      mode: info.mode,
      command: commandLabel,
      dbPath: effectiveDbPath,
      errorKind: 'launcher_not_found',
      errorMessage: `找不到 MCP 启动器文件：${effectiveLauncher}`,
      steps,
    });
  }

  const dbStatus = checkDbReadable(effectiveDbPath, existsSyncFn, accessSyncFn);
  if (!dbStatus.exists) {
    steps.push({
      id: 'spawn',
      label: '启动 MCP 子进程',
      state: 'error',
      durationMs: Math.max(0, nowFn() - startedAt),
      detail: `数据库不存在：${effectiveDbPath}`,
    });
    return makeFailure({
      checkedAt: nowFn(),
      startedAt,
      mode: info.mode,
      command: commandLabel,
      dbPath: effectiveDbPath,
      errorKind: 'db_not_found',
      errorMessage: `未找到本地数据库文件：${effectiveDbPath}（请先启动桌面端初始化数据目录）`,
      steps,
    });
  }
  if (!dbStatus.readable) {
    steps.push({
      id: 'spawn',
      label: '启动 MCP 子进程',
      state: 'error',
      durationMs: Math.max(0, nowFn() - startedAt),
      detail: `数据库不可读：${effectiveDbPath}`,
    });
    return makeFailure({
      checkedAt: nowFn(),
      startedAt,
      mode: info.mode,
      command: commandLabel,
      dbPath: effectiveDbPath,
      errorKind: 'db_unreadable',
      errorMessage: `本地数据库不可读（权限不足或被锁定）：${effectiveDbPath}`,
      steps,
    });
  }

  if (
    useCmdLauncher &&
    platform === 'win32' &&
    (CMD_UNSAFE_CHARS_RE.test(effectiveLauncher) || CMD_UNSAFE_CHARS_RE.test(effectiveDbPath))
  ) {
    steps.push({
      id: 'spawn',
      label: '启动 MCP 子进程',
      state: 'error',
      durationMs: Math.max(0, nowFn() - startedAt),
      detail: '路径包含非法字符',
    });
    return makeFailure({
      checkedAt: nowFn(),
      startedAt,
      mode: info.mode,
      command: commandLabel,
      dbPath: effectiveDbPath,
      errorKind: 'unsafe_path',
      errorMessage: '启动器或数据库路径包含不受支持的特殊字符，已拒绝执行。',
      steps,
    });
  }

  // 2) Spawn stdio subprocess (matching external MCP clients)
  let spawnCmd: string;
  let spawnArgs: string[];
  let spawnOpts: SpawnOptions;
  const childEnv: NodeJS.ProcessEnv = {
    ...(options.env ?? process.env),
    MC_DATA_DIR: path.dirname(effectiveDbPath),
    PYTHONUTF8: '1',
    PYTHONIOENCODING: 'utf-8',
  };

  if (useCmdLauncher && platform === 'win32' && /\.cmd$|\.bat$/i.test(effectiveLauncher)) {
    spawnCmd = process.env.COMSPEC || 'cmd.exe';
    // windowsVerbatimArguments avoids Node escaping inner quotes around spaced paths like "Meeting Copilot".
    spawnArgs = ['/d', '/s', '/c', `""${effectiveLauncher}" --db "${effectiveDbPath}""`];
    spawnOpts = {
      cwd: path.dirname(effectiveLauncher),
      env: childEnv,
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true,
      windowsVerbatimArguments: true,
    };
  } else if (useCmdLauncher) {
    spawnCmd = effectiveLauncher;
    spawnArgs = ['--db', effectiveDbPath];
    spawnOpts = {
      cwd: path.dirname(effectiveLauncher),
      env: childEnv,
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true,
    };
  } else {
    spawnCmd = info.command;
    spawnArgs = ['-m', 'app.mcp_server', '--db', effectiveDbPath];
    spawnOpts = {
      cwd: info.cwd,
      env: childEnv,
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true,
    };
  }

  const spawnStartedAt = nowFn();
  let proc: ChildProcess;
  try {
    proc = spawnFn(spawnCmd, spawnArgs, spawnOpts);
  } catch (err) {
    steps.push({
      id: 'spawn',
      label: '启动 MCP 子进程',
      state: 'error',
      durationMs: Math.max(0, nowFn() - spawnStartedAt),
      detail: err instanceof Error ? err.message : String(err),
    });
    return makeFailure({
      checkedAt: nowFn(),
      startedAt,
      mode: info.mode,
      command: commandLabel,
      dbPath: effectiveDbPath,
      errorKind: 'spawn_failed',
      errorMessage: `启动 MCP 子进程失败：${err instanceof Error ? err.message : String(err)}`,
      steps,
    });
  }

  steps.push({
    id: 'spawn',
    label: '启动 MCP 子进程',
    state: 'ok',
    durationMs: Math.max(0, nowFn() - spawnStartedAt),
    detail: useCmdLauncher ? path.basename(effectiveLauncher) : 'python -m app.mcp_server',
  });

  // 3) JSON-RPC handshake: initialize -> tools/list
  const stderrChunks: string[] = [];
  let stdoutBuffer = '';
  const pendingWaiters = new Map<
    number,
    {
      resolve: (msg: Record<string, unknown>) => void;
      reject: (err: Error & { errorKind?: McpProbeErrorKind }) => void;
    }
  >();

  let exitedError: (Error & { errorKind?: McpProbeErrorKind }) | null = null;
  const rejectAllPending = (err: Error & { errorKind?: McpProbeErrorKind }) => {
    exitedError = err;
    for (const waiter of pendingWaiters.values()) {
      waiter.reject(err);
    }
    pendingWaiters.clear();
  };

  const timeoutHandle = setTimeout(() => {
    const err = Object.assign(new Error(`MCP 握手超时（超过 ${timeoutMs}ms）`), {
      errorKind: 'handshake_timeout' as McpProbeErrorKind,
    });
    rejectAllPending(err);
  }, timeoutMs);

  proc.stderr?.on('data', (chunk: Buffer | string) => {
    if (stderrChunks.join('').length < MAX_STDERR_CHARS * 2) {
      stderrChunks.push(typeof chunk === 'string' ? chunk : chunk.toString('utf8'));
    }
  });

  proc.stdout?.on('data', (chunk: Buffer | string) => {
    stdoutBuffer += typeof chunk === 'string' ? chunk : chunk.toString('utf8');
    let newlineIndex = stdoutBuffer.indexOf('\n');
    while (newlineIndex >= 0) {
      const line = stdoutBuffer.slice(0, newlineIndex).trim();
      stdoutBuffer = stdoutBuffer.slice(newlineIndex + 1);
      newlineIndex = stdoutBuffer.indexOf('\n');
      if (!line) {
        continue;
      }
      let parsed: unknown;
      try {
        parsed = JSON.parse(line);
      } catch {
        const err = Object.assign(new Error(`MCP 返回了非 JSON 输出：${line.slice(0, 120)}`), {
          errorKind: 'protocol_error' as McpProbeErrorKind,
        });
        rejectAllPending(err);
        return;
      }
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        const record = parsed as Record<string, unknown>;
        const id = record.id;
        if (typeof id === 'number' && pendingWaiters.has(id)) {
          const waiter = pendingWaiters.get(id)!;
          pendingWaiters.delete(id);
          waiter.resolve(record);
        }
      }
    }
  });

  proc.once('error', (err) => {
    const wrapped = Object.assign(new Error(`MCP 进程启动异常：${err.message}`), {
      errorKind: 'spawn_failed' as McpProbeErrorKind,
    });
    rejectAllPending(wrapped);
  });

  proc.once('exit', (code, signal) => {
    if (pendingWaiters.size > 0) {
      const err = Object.assign(
        new Error(
          `MCP 进程提前退出（exit=${String(code)}, signal=${String(signal)}）`,
        ),
        { errorKind: 'process_exited' as McpProbeErrorKind },
      );
      rejectAllPending(err);
    }
  });

  const sendRequest = (
    id: number,
    method: string,
    params: Record<string, unknown>,
  ): Promise<Record<string, unknown>> => {
    if (exitedError) {
      return Promise.reject(exitedError);
    }
    return new Promise((resolve, reject) => {
      pendingWaiters.set(id, { resolve, reject });
      const frame = `${JSON.stringify({ jsonrpc: '2.0', id, method, params })}\n`;
      try {
        proc.stdin?.write(frame, 'utf8', (writeErr) => {
          if (writeErr && pendingWaiters.has(id)) {
            pendingWaiters.delete(id);
            reject(
              Object.assign(new Error(`写入 MCP stdin 失败：${writeErr.message}`), {
                errorKind: 'process_exited' as McpProbeErrorKind,
              }),
            );
          }
        });
      } catch (err) {
        pendingWaiters.delete(id);
        reject(
          Object.assign(
            new Error(`写入 MCP stdin 异常：${err instanceof Error ? err.message : String(err)}`),
            { errorKind: 'process_exited' as McpProbeErrorKind },
          ),
        );
      }
    });
  };

  let initStepAt = nowFn();
  let toolsStepAt = nowFn();
  try {
    initStepAt = nowFn();
    const initResp = await sendRequest(1, 'initialize', {
      protocolVersion: MCP_SERVER_META.protocolVersion,
      capabilities: {},
      clientInfo: {
        name: 'meeting-copilot-desktop-self-check',
        version: '1.0.0',
      },
    });
    if (initResp.error && typeof initResp.error === 'object') {
      const msg = String((initResp.error as Record<string, unknown>).message ?? 'initialize 失败');
      throw Object.assign(new Error(`initialize 返回错误：${msg}`), {
        errorKind: 'protocol_error' as McpProbeErrorKind,
      });
    }
    const initResult = (initResp.result ?? {}) as Record<string, unknown>;
    const serverInfoRaw = (initResult.serverInfo ?? {}) as Record<string, unknown>;
    const serverName = typeof serverInfoRaw.name === 'string' ? serverInfoRaw.name : '';
    const serverVersion = typeof serverInfoRaw.version === 'string' ? serverInfoRaw.version : '';
    const protocolVersion =
      typeof initResult.protocolVersion === 'string' ? initResult.protocolVersion : '';
    if (!serverName || !protocolVersion) {
      throw Object.assign(new Error('initialize 响应缺少 serverInfo.name 或 protocolVersion'), {
        errorKind: 'protocol_error' as McpProbeErrorKind,
      });
    }
    steps.push({
      id: 'initialize',
      label: '协议握手 initialize',
      state: 'ok',
      durationMs: Math.max(0, nowFn() - initStepAt),
      detail: `${serverName} · ${protocolVersion}`,
    });

    // Notify initialized (MCP spec notification, no id, no reply expected)
    try {
      proc.stdin?.write(
        `${JSON.stringify({ jsonrpc: '2.0', method: 'notifications/initialized' })}\n`,
        'utf8',
      );
    } catch {
      // ignore if stream already closing
    }

    toolsStepAt = nowFn();
    const toolsResp = await sendRequest(2, 'tools/list', {});
    if (toolsResp.error && typeof toolsResp.error === 'object') {
      const msg = String((toolsResp.error as Record<string, unknown>).message ?? 'tools/list 失败');
      throw Object.assign(new Error(`tools/list 返回错误：${msg}`), {
        errorKind: 'protocol_error' as McpProbeErrorKind,
      });
    }
    const toolsResult = (toolsResp.result ?? {}) as Record<string, unknown>;
    const toolsRaw = Array.isArray(toolsResult.tools) ? toolsResult.tools : null;
    if (!toolsRaw) {
      throw Object.assign(new Error('tools/list 响应缺少 tools 数组'), {
        errorKind: 'protocol_error' as McpProbeErrorKind,
      });
    }
    const tools: McpToolInfo[] = toolsRaw
      .filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === 'object')
      .map((item) => ({
        name: String(item.name ?? ''),
        description: String(item.description ?? ''),
        inputSchema:
          item.inputSchema && typeof item.inputSchema === 'object'
            ? (item.inputSchema as Record<string, unknown>)
            : undefined,
      }))
      .filter((tool) => tool.name.length > 0);

    steps.push({
      id: 'tools_list',
      label: '读取工具列表 tools/list',
      state: 'ok',
      durationMs: Math.max(0, nowFn() - toolsStepAt),
      detail: `发现 ${tools.length} 个只读工具`,
    });

    const closeStartedAt = nowFn();
    clearTimeout(timeoutHandle);
    await terminateChildTree(proc, spawnFn, platform);
    steps.push({
      id: 'close',
      label: '关闭并清理子进程',
      state: 'ok',
      durationMs: Math.max(0, nowFn() - closeStartedAt),
      detail: '已正常退出，无残留进程',
    });

    return {
      ok: true,
      checkedAt: nowFn(),
      durationMs: Math.max(0, nowFn() - startedAt),
      mode: info.mode,
      command: commandLabel,
      dbPath: effectiveDbPath,
      serverInfo: {
        name: serverName,
        version: serverVersion,
      },
      protocolVersion,
      tools,
      toolCount: tools.length,
      steps,
    };
  } catch (err) {
    clearTimeout(timeoutHandle);
    const typedErr = err as Error & { errorKind?: McpProbeErrorKind };
    const failedStepId: McpProbeStepId = steps.some((s) => s.id === 'initialize')
      ? 'tools_list'
      : 'initialize';
    const failedLabel =
      failedStepId === 'initialize' ? '协议握手 initialize' : '读取工具列表 tools/list';
    steps.push({
      id: failedStepId,
      label: failedLabel,
      state: 'error',
      durationMs: Math.max(
        0,
        nowFn() - (failedStepId === 'initialize' ? initStepAt : toolsStepAt),
      ),
      detail: typedErr.message,
    });

    const closeStartedAt = nowFn();
    await terminateChildTree(proc, spawnFn, platform);
    steps.push({
      id: 'close',
      label: '关闭并清理子进程',
      state: 'ok',
      durationMs: Math.max(0, nowFn() - closeStartedAt),
      detail: '已清理子进程',
    });

    return makeFailure({
      checkedAt: nowFn(),
      startedAt,
      mode: info.mode,
      command: commandLabel,
      dbPath: effectiveDbPath,
      errorKind: typedErr.errorKind ?? 'protocol_error',
      errorMessage: typedErr.message || 'MCP 自检失败',
      stderrSnippet: safeStderr(stderrChunks),
      steps,
    });
  }
}
