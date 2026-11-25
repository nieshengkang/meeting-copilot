// @vitest-environment node
import { EventEmitter } from 'node:events';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';
import { PassThrough } from 'node:stream';
import type { ChildProcess } from 'node:child_process';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  assertLoopbackUrl,
  BackendManager,
  generateAuthToken,
  mergeNoProxyEnv,
  parseServerReadyLine,
  resolveBackendLaunchConfig,
  type SpawnLike,
} from '../electron/backendManager';

class FakeChildProcess extends EventEmitter {
  pid = 43210;
  exitCode: number | null = null;
  killed = false;
  stdout = new PassThrough({ highWaterMark: 4096 });
  stderr = new PassThrough({ highWaterMark: 4096 });
  killCalls: Array<NodeJS.Signals | number | undefined> = [];

  kill(signal?: NodeJS.Signals | number): boolean {
    this.killCalls.push(signal);
    this.killed = true;
    this.exitCode = 0;
    queueMicrotask(() => {
      this.emit('exit', 0, signal ?? null);
    });
    return true;
  }
}

describe('BackendManager & helpers', () => {
  let tmpDir: string;

  beforeEach(() => {
    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'mc-backend-mgr-'));
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  it('generates >= 32-byte high-entropy unique auth tokens', () => {
    const t1 = generateAuthToken();
    const t2 = generateAuthToken();
    expect(t1.length).toBeGreaterThanOrEqual(64);
    expect(t2.length).toBeGreaterThanOrEqual(64);
    expect(t1).not.toBe(t2);
  });

  it('parses valid server.ready JSON and rejects non-loopback hosts', () => {
    expect(parseServerReadyLine('INFO: Uvicorn starting...')).toBeNull();

    const parsed = parseServerReadyLine(
      '{"event":"server.ready","host":"127.0.0.1","port":54321,"version":"0.1.0"}',
    );
    expect(parsed).toEqual({
      event: 'server.ready',
      host: '127.0.0.1',
      port: 54321,
      version: '0.1.0',
    });

    expect(() =>
      parseServerReadyLine(
        '{"event":"server.ready","host":"0.0.0.0","port":54321,"version":"0.1.0"}',
      ),
    ).toThrow(/non-loopback/i);
  });

  it('enforces loopback-only URLs for external backend mode', () => {
    expect(assertLoopbackUrl('http://127.0.0.1:8765').hostname).toBe('127.0.0.1');
    expect(assertLoopbackUrl('http://localhost:8765').hostname).toBe('localhost');
    expect(() => assertLoopbackUrl('http://0.0.0.0:8765')).toThrow(/loopback/i);
    expect(() => assertLoopbackUrl('https://evil.example.com')).toThrow(/loopback/i);
  });

  it('spawns Python backend with MC_HOST=127.0.0.1 & MC_PORT=0, verifies health, syncs secrets, and stops cleanly', async () => {
    vi.stubEnv('HTTP_PROXY', 'http://127.0.0.1:1');
    vi.stubEnv('HTTPS_PROXY', 'http://127.0.0.1:1');
    vi.stubEnv('ALL_PROXY', 'http://127.0.0.1:1');
    vi.stubEnv('NO_PROXY', '.should-not-be-inherited');
    const fakeChild = new FakeChildProcess();
    let capturedEnv: NodeJS.ProcessEnv | undefined;

    const spawnMock: SpawnLike = vi.fn((_cmd, _args, options) => {
      capturedEnv = options.env;
      setTimeout(() => {
        fakeChild.stdout.write('INFO: booting backend\n');
        fakeChild.stdout.write(
          '{"event":"server.ready","host":"127.0.0.1","port":55123,"version":"0.1.0"}\n',
        );
      }, 10);
      return fakeChild as unknown as ChildProcess;
    });

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith('/api/v1/health')) {
        return new Response(
          JSON.stringify({ status: 'ok', version: '0.1.0', uptime_ms: 55 }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.endsWith('/api/v1/runtime/secrets')) {
        expect(init?.method).toBe('PUT');
        expect((init?.headers as Record<string, string>)['X-MC-Token']).toBe(
          capturedEnv?.MC_AUTH_TOKEN,
        );
        return new Response(
          JSON.stringify({
            synced: true,
            asr_configured: false,
            llm_key_count: 1,
            embedding_configured: false,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      return new Response('not found', { status: 404 });
    });

    const manager = new BackendManager({
      dataDir: tmpDir,
      spawnFn: spawnMock,
      fetchFn: fetchMock,
      readyTimeoutMs: 2000,
      healthTimeoutMs: 2000,
      resolveSystemProxy: async () => ({
        state: 'proxy',
        proxyUrl: 'http://127.0.0.1:7890',
        raw: 'PROXY 127.0.0.1:7890',
        source: 'windows',
        message: 'resolved',
      }),
    });

    const conn = await manager.start();
    expect(conn.state).toBe('ready');
    expect(conn.mode).toBe('managed');
    expect(conn.baseUrl).toBe('http://127.0.0.1:55123');
    expect(conn.wsUrl).toBe('ws://127.0.0.1:55123/ws/events');
    expect(capturedEnv?.MC_HOST).toBe('127.0.0.1');
    expect(capturedEnv?.MC_PORT).toBe('0');
    expect(capturedEnv?.MC_DATA_DIR).toBe(tmpDir);
    expect((capturedEnv?.MC_AUTH_TOKEN ?? '').length).toBeGreaterThanOrEqual(64);
    expect(capturedEnv?.NO_PROXY).toContain('127.0.0.1');
    expect(capturedEnv?.NO_PROXY).toContain('localhost');
    expect(capturedEnv?.no_proxy).toContain('127.0.0.1');
    expect(capturedEnv?.no_proxy).toContain('localhost');
    expect(capturedEnv?.HTTP_PROXY).toBeUndefined();
    expect(capturedEnv?.HTTPS_PROXY).toBeUndefined();
    expect(capturedEnv?.ALL_PROXY).toBeUndefined();
    expect(capturedEnv?.http_proxy).toBeUndefined();
    expect(capturedEnv?.https_proxy).toBeUndefined();
    expect(capturedEnv?.all_proxy).toBeUndefined();
    expect(capturedEnv?.NO_PROXY).not.toContain('should-not-be-inherited');
    expect(capturedEnv?.MC_SYSTEM_PROXY_STATE).toBe('proxy');
    expect(capturedEnv?.MC_SYSTEM_PROXY_URL).toBe('http://127.0.0.1:7890');

    const syncRes = await manager.syncSecrets({
      asr: null,
      llm_keys: { 'deepseek-1': 'sk-runtime-only' },
      embedding_api_key: null,
      proxy_password: null,
    });
    expect(syncRes.synced).toBe(true);
    expect(syncRes.llm_key_count).toBe(1);

    await manager.stop();
    expect(fakeChild.killCalls).toContain('SIGTERM');
    expect(manager.getConnectionInfo().state).toBe('stopped');
  });

  it('supports external backend mode via MC_BACKEND_URL without spawning a child process', async () => {
    const spawnMock = vi.fn();
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify({ status: 'ok', version: '0.1.0', uptime_ms: 999 }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );

    const externalToken = 'e'.repeat(64);
    const manager = new BackendManager({
      dataDir: tmpDir,
      externalBackendUrl: 'http://127.0.0.1:8765',
      authToken: externalToken,
      spawnFn: spawnMock as unknown as SpawnLike,
      fetchFn: fetchMock,
    });

    const conn = await manager.start();
    expect(spawnMock).not.toHaveBeenCalled();
    expect(conn.mode).toBe('external');
    expect(conn.state).toBe('ready');
    expect(conn.baseUrl).toBe('http://127.0.0.1:8765');
    expect(conn.token).toBe(externalToken);
  });

  it('fails closed to unavailable system proxy without leaking ambient proxy env', async () => {
    vi.stubEnv('HTTP_PROXY', 'http://127.0.0.1:1');
    vi.stubEnv('ALL_PROXY', 'http://127.0.0.1:1');
    const fakeChild = new FakeChildProcess();
    let capturedEnv: NodeJS.ProcessEnv | undefined;

    const spawnMock: SpawnLike = vi.fn((_cmd, _args, options) => {
      capturedEnv = options.env;
      setTimeout(() => {
        fakeChild.stdout.write(
          '{"event":"server.ready","host":"127.0.0.1","port":55126,"version":"0.1.0"}\n',
        );
      }, 5);
      return fakeChild as unknown as ChildProcess;
    });
    const manager = new BackendManager({
      dataDir: tmpDir,
      spawnFn: spawnMock,
      fetchFn: vi.fn(async () =>
        new Response(JSON.stringify({ status: 'ok', version: '0.1.0', uptime_ms: 1 }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      ),
      readyTimeoutMs: 2000,
      healthTimeoutMs: 2000,
      resolveSystemProxy: async () => {
        throw new Error('PAC resolution failed');
      },
    });

    await manager.start();
    expect(capturedEnv?.MC_SYSTEM_PROXY_STATE).toBe('unavailable');
    expect(capturedEnv?.MC_SYSTEM_PROXY_URL).toBeUndefined();
    expect(capturedEnv?.HTTP_PROXY).toBeUndefined();
    expect(capturedEnv?.ALL_PROXY).toBeUndefined();
    await manager.stop();
  });

  it('continuously drains stdout/stderr pipes after server.ready to prevent Windows pipe buffer deadlock', async () => {
    const fakeChild = new FakeChildProcess();
    const spawnMock: SpawnLike = vi.fn(() => {
      setTimeout(() => {
        fakeChild.stdout.write(
          '{"event":"server.ready","host":"127.0.0.1","port":55124,"version":"0.1.0"}\n',
        );
      }, 5);
      return fakeChild as unknown as ChildProcess;
    });

    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify({ status: 'ok', version: '0.1.0', uptime_ms: 10 }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );

    const manager = new BackendManager({
      dataDir: tmpDir,
      spawnFn: spawnMock,
      fetchFn: fetchMock,
      readyTimeoutMs: 2000,
      healthTimeoutMs: 2000,
    });

    const conn = await manager.start();

    // Verify both pipes remain actively flowing after server.ready
    expect(fakeChild.stdout.readableFlowing).toBe(true);
    expect(fakeChild.stderr.readableFlowing).toBe(true);
    expect(fakeChild.stdout.listenerCount('data')).toBeGreaterThan(0);
    expect(fakeChild.stderr.listenerCount('data')).toBeGreaterThan(0);

    // Blast > 128KB across 4KB highWaterMark pipes (must drain without stalling)
    const bigPayload = 'x'.repeat(1024);
    let allWritesAccepted = true;
    for (let i = 0; i < 150; i += 1) {
      if (!fakeChild.stdout.write(`INFO line ${i} ${bigPayload}\n`)) {
        allWritesAccepted = false;
      }
      if (!fakeChild.stderr.write(`WARN line ${i} token=${conn.token} ${bigPayload}\n`)) {
        allWritesAccepted = false;
      }
    }

    expect(allWritesAccepted).toBe(true);
    expect(fakeChild.stdout.readableLength).toBe(0);
    expect(fakeChild.stderr.readableLength).toBe(0);

    // Bounded ring buffer and zero secret/token leakage in retained logs
    const logs = manager.getRecentLogs();
    expect(logs.length).toBeLessThanOrEqual(80);
    for (const line of logs) {
      expect(line).not.toContain(conn.token);
    }

    await manager.stop();
  });

  it('kills orphan child process when health check fails after server.ready', async () => {
    const fakeChild = new FakeChildProcess();
    const spawnMock: SpawnLike = vi.fn(() => {
      setTimeout(() => {
        fakeChild.stdout.write(
          '{"event":"server.ready","host":"127.0.0.1","port":55125,"version":"0.1.0"}\n',
        );
      }, 5);
      return fakeChild as unknown as ChildProcess;
    });

    const fetchMock = vi.fn(async () => new Response('unhealthy', { status: 503 }));

    const manager = new BackendManager({
      dataDir: tmpDir,
      spawnFn: spawnMock,
      fetchFn: fetchMock,
      readyTimeoutMs: 2000,
      healthTimeoutMs: 200,
    });

    await expect(manager.start()).rejects.toThrow(/health check failed/i);
    expect(fakeChild.killCalls).toContain('SIGTERM');
    expect(manager.getConnectionInfo().state).toBe('error');
  });

  it('kills orphan child process when server.ready handshake times out', async () => {
    const fakeChild = new FakeChildProcess();
    const spawnMock: SpawnLike = vi.fn(() => fakeChild as unknown as ChildProcess);

    const manager = new BackendManager({
      dataDir: tmpDir,
      spawnFn: spawnMock,
      readyTimeoutMs: 50,
      healthTimeoutMs: 200,
    });

    await expect(manager.start()).rejects.toThrow(/timed out waiting for python backend/i);
    expect(fakeChild.killCalls).toContain('SIGTERM');
    expect(manager.getConnectionInfo().state).toBe('error');
  });

  it('merges existing NO_PROXY values with 127.0.0.1 and localhost without duplicates', () => {
    expect(mergeNoProxyEnv(undefined, undefined)).toBe('127.0.0.1,localhost');
    expect(mergeNoProxyEnv('corp.internal,127.0.0.1', 'LOCALHOST,10.0.0.0/8')).toBe(
      'corp.internal,127.0.0.1,localhost,10.0.0.0/8',
    );
  });

  it('resolves packaged Windows sidecar executable cleanly and lets MC_PYTHON_BIN override it', () => {
    const fakeSidecar = path.join(tmpDir, 'backend', 'meeting-copilot-backend.exe');
    fs.mkdirSync(path.dirname(fakeSidecar), { recursive: true });
    fs.writeFileSync(fakeSidecar, 'placeholder');

    const packaged = resolveBackendLaunchConfig(
      { packagedExecutable: fakeSidecar },
      {},
      tmpDir,
    );
    expect(packaged).toEqual({
      command: fakeSidecar,
      args: [],
      cwd: path.dirname(fakeSidecar),
      isPackagedSidecar: true,
    });

    // Explicit MC_PYTHON_BIN overrides packaged sidecar for debugging/testing
    const overridden = resolveBackendLaunchConfig(
      { packagedExecutable: fakeSidecar },
      { MC_PYTHON_BIN: 'C:\\custom\\python.exe', MC_BACKEND_CWD: 'C:\\custom\\backend' },
      tmpDir,
    );
    expect(overridden).toEqual({
      command: 'C:\\custom\\python.exe',
      args: ['-u', '-m', 'app.main'],
      cwd: 'C:\\custom\\backend',
      isPackagedSidecar: false,
    });

    // Whitespace backendCwd falls back cleanly instead of passing empty cwd
    const whitespaceCwd = resolveBackendLaunchConfig(
      { packagedExecutable: fakeSidecar, backendCwd: '   ' },
      { MC_BACKEND_CWD: '  ' },
      tmpDir,
    );
    expect(whitespaceCwd.cwd).toBe(path.dirname(fakeSidecar));

    // Missing packaged executable fails with an actionable reinstall message
    const missingExe = path.join(tmpDir, 'backend', 'does-not-exist.exe');
    expect(() =>
      resolveBackendLaunchConfig({ packagedExecutable: missingExe }, {}, tmpDir),
    ).toThrow(/packaged backend executable not found/i);
  });

  it('spawns packaged sidecar with empty args and UTF-8 Python stdio env vars', async () => {
    vi.stubEnv('MC_PYTHON_BIN', '');
    vi.stubEnv('MC_BACKEND_CWD', '');
    const fakeSidecar = path.join(tmpDir, 'sidecar', 'meeting-copilot-backend.exe');
    fs.mkdirSync(path.dirname(fakeSidecar), { recursive: true });
    fs.writeFileSync(fakeSidecar, 'placeholder');

    const fakeChild = new FakeChildProcess();
    let capturedCmd = '';
    let capturedArgs: readonly string[] = [];
    let capturedCwd: string | URL | undefined;
    let capturedEnv: NodeJS.ProcessEnv | undefined;

    const spawnMock: SpawnLike = vi.fn((cmd, args, options) => {
      capturedCmd = cmd;
      capturedArgs = args;
      capturedCwd = options.cwd;
      capturedEnv = options.env;
      setTimeout(() => {
        fakeChild.stdout.write(
          '{"event":"server.ready","host":"127.0.0.1","port":55200,"version":"0.1.0"}\n',
        );
      }, 5);
      return fakeChild as unknown as ChildProcess;
    });

    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify({ status: 'ok', version: '0.1.0', uptime_ms: 12 }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );

    const manager = new BackendManager({
      dataDir: tmpDir,
      packagedExecutable: fakeSidecar,
      spawnFn: spawnMock,
      fetchFn: fetchMock,
      readyTimeoutMs: 2000,
      healthTimeoutMs: 2000,
    });

    const conn = await manager.start();
    expect(conn.state).toBe('ready');
    expect(capturedCmd).toBe(fakeSidecar);
    expect(capturedArgs).toEqual([]);
    expect(capturedCwd).toBe(path.dirname(fakeSidecar));
    expect(capturedEnv?.PYTHONUTF8).toBe('1');
    expect(capturedEnv?.PYTHONIOENCODING).toBe('utf-8');

    await manager.stop();
  });
});
