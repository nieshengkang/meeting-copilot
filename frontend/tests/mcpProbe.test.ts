import { EventEmitter } from 'node:events';
import { PassThrough } from 'node:stream';
import type { ChildProcess } from 'node:child_process';
import { describe, expect, it, vi } from 'vitest';
import {
  resolveMcpConfigInfo,
  runMcpSelfCheck,
  type McpSpawnLike,
} from '../electron/mcpProbe';

function createFakeChild(
  handler: (msg: Record<string, unknown>) => Record<string, unknown> | null,
  options?: { stderrText?: string; exitImmediatelyCode?: number; hang?: boolean },
): ChildProcess {
  const proc = new EventEmitter() as unknown as ChildProcess & {
    stdin: PassThrough;
    stdout: PassThrough;
    stderr: PassThrough;
    pid: number;
    exitCode: number | null;
    killed: boolean;
    kill: (signal?: string) => boolean;
  };
  proc.stdin = new PassThrough();
  proc.stdout = new PassThrough();
  proc.stderr = new PassThrough();
  proc.pid = 42424;
  proc.exitCode = null;
  proc.killed = false;
  proc.kill = vi.fn(() => {
    proc.killed = true;
    proc.exitCode = 0;
    proc.emit('exit', 0, 'SIGKILL');
    proc.emit('close', 0, 'SIGKILL');
    return true;
  });

  if (options?.stderrText) {
    setTimeout(() => {
      proc.stderr.write(options.stderrText);
    }, 5);
  }

  if (options?.exitImmediatelyCode !== undefined) {
    setTimeout(() => {
      proc.exitCode = options.exitImmediatelyCode!;
      proc.emit('exit', options.exitImmediatelyCode, null);
      proc.emit('close', options.exitImmediatelyCode, null);
    }, 5);
    return proc;
  }

  let buffer = '';
  proc.stdin.on('data', (chunk) => {
    if (options?.hang) {
      return;
    }
    buffer += chunk.toString('utf8');
    let nl = buffer.indexOf('\n');
    while (nl >= 0) {
      const line = buffer.slice(0, nl).trim();
      buffer = buffer.slice(nl + 1);
      nl = buffer.indexOf('\n');
      if (!line) continue;
      const parsed = JSON.parse(line) as Record<string, unknown>;
      const reply = handler(parsed);
      if (reply) {
        proc.stdout.write(`${JSON.stringify(reply)}\n`);
      }
    }
  });

  proc.stdin.on('end', () => {
    if (proc.exitCode === null) {
      proc.exitCode = 0;
      proc.emit('exit', 0, null);
      proc.emit('close', 0, null);
    }
  });

  return proc;
}

describe('electron/mcpProbe', () => {
  it('resolves packaged launcher inside resources/ without hardcoding app root guesses', () => {
    const info = resolveMcpConfigInfo({
      isPackaged: true,
      resourcesPath: 'C:\\Users\\demo\\AppData\\Local\\Programs\\Meeting Copilot\\resources',
      dataDir: 'C:\\Users\\demo\\AppData\\Roaming\\Meeting Copilot\\data',
      existsSyncFn: (p) =>
        p.endsWith('meeting-copilot-mcp.cmd') || p.endsWith('meeting_copilot.db'),
      accessSyncFn: () => undefined,
    });

    expect(info.mode).toBe('packaged');
    expect(info.command).toContain('resources');
    expect(info.command).toContain('meeting-copilot-mcp.cmd');
    expect(info.launcherExists).toBe(true);
    expect(info.dbExists).toBe(true);
    expect(info.dbReadable).toBe(true);
    expect(info.configSnippets.claudeDesktop).toContain('meeting-copilot-mcp.cmd');
    expect(info.configSnippets.cursor).toContain('MC_DATA_DIR');
    expect(info.configSnippets.deepseekHarness).toContain('@deepseek-ai/dsh-mcp-client');
  });

  it('resolves development mode to python -m app.mcp_server', () => {
    const info = resolveMcpConfigInfo({
      isPackaged: false,
      resourcesPath: 'C:\\nonexistent\\resources',
      dataDir: 'D:\\mc-data',
      pythonBin: 'python3',
      backendCwd: 'D:\\repo\\backend',
      existsSyncFn: () => false,
    });

    expect(info.mode).toBe('development');
    expect(info.command).toBe('python3');
    expect(info.args).toEqual(['-m', 'app.mcp_server']);
    expect(info.cwd).toBe('D:\\repo\\backend');
    expect(info.dbExists).toBe(false);
    expect(info.configSnippets.claudeDesktop).toContain('"app.mcp_server"');
  });

  it('completes initialize -> tools/list -> clean close on healthy stdio MCP process', async () => {
    const fakeSpawn: McpSpawnLike = vi.fn(() =>
      createFakeChild((msg) => {
        if (msg.method === 'initialize') {
          return {
            jsonrpc: '2.0',
            id: msg.id,
            result: {
              protocolVersion: '2025-06-18',
              capabilities: { tools: {} },
              serverInfo: { name: 'meeting-copilot-mcp', version: '1.0.0' },
            },
          };
        }
        if (msg.method === 'tools/list') {
          return {
            jsonrpc: '2.0',
            id: msg.id,
            result: {
              tools: [
                { name: 'list_meetings', description: 'List local meetings' },
                { name: 'search_kb', description: 'Local BM25 search' },
              ],
            },
          };
        }
        return null;
      }),
    );

    const result = await runMcpSelfCheck({
      isPackaged: true,
      resourcesPath: 'C:\\App\\resources',
      dataDir: 'C:\\Data',
      existsSyncFn: () => true,
      accessSyncFn: () => undefined,
      spawnFn: fakeSpawn,
      platform: 'win32',
    });

    expect(result.ok).toBe(true);
    expect(result.serverInfo).toEqual({ name: 'meeting-copilot-mcp', version: '1.0.0' });
    expect(result.protocolVersion).toBe('2025-06-18');
    expect(result.toolCount).toBe(2);
    expect(result.tools.map((t) => t.name)).toEqual(['list_meetings', 'search_kb']);
    expect(result.steps.map((s) => `${s.id}:${s.state}`)).toEqual([
      'spawn:ok',
      'initialize:ok',
      'tools_list:ok',
      'close:ok',
    ]);
  });

  it('fails clearly when launcher path is missing', async () => {
    const result = await runMcpSelfCheck({
      isPackaged: true,
      resourcesPath: 'C:\\App\\resources',
      dataDir: 'C:\\Data',
      overrideLauncherPath: 'C:\\missing\\meeting-copilot-mcp.cmd',
      existsSyncFn: (p) => p.endsWith('meeting_copilot.db'),
      accessSyncFn: () => undefined,
    });

    expect(result.ok).toBe(false);
    expect(result.errorKind).toBe('launcher_not_found');
    expect(result.errorMessage).toContain('找不到 MCP 启动器文件');
  });

  it('fails clearly when database is unreadable', async () => {
    const result = await runMcpSelfCheck({
      isPackaged: false,
      resourcesPath: 'C:\\App\\resources',
      dataDir: 'C:\\Data',
      existsSyncFn: (p) => p.endsWith('meeting_copilot.db'),
      accessSyncFn: () => {
        throw new Error('EACCES');
      },
    });

    expect(result.ok).toBe(false);
    expect(result.errorKind).toBe('db_unreadable');
    expect(result.errorMessage).toContain('不可读');
  });

  it('cleans up hung subprocess on handshake timeout', async () => {
    const fakeProc = createFakeChild(() => null, { hang: true });
    const fakeSpawn: McpSpawnLike = vi.fn(() => fakeProc);

    const result = await runMcpSelfCheck({
      isPackaged: false,
      resourcesPath: 'C:\\App\\resources',
      dataDir: 'C:\\Data',
      existsSyncFn: () => true,
      accessSyncFn: () => undefined,
      spawnFn: fakeSpawn,
      timeoutMs: 500,
    });

    expect(result.ok).toBe(false);
    expect(result.errorKind).toBe('handshake_timeout');
    expect(result.errorMessage).toContain('超时');
    expect(fakeProc.exitCode).toBe(0);
    expect(result.steps.some((s) => s.id === 'close' && s.state === 'ok')).toBe(true);
  });
});
