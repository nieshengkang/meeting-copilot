// @vitest-environment node
import { EventEmitter } from 'node:events';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';
import type { ChildProcess } from 'node:child_process';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  assertLoopbackUrl,
  BackendManager,
  generateAuthToken,
  parseServerReadyLine,
  type SpawnLike,
} from '../electron/backendManager';

class FakeChildProcess extends EventEmitter {
  pid = 43210;
  exitCode: number | null = null;
  killed = false;
  stdout = new EventEmitter();
  stderr = new EventEmitter();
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
    const fakeChild = new FakeChildProcess();
    let capturedEnv: NodeJS.ProcessEnv | undefined;

    const spawnMock: SpawnLike = vi.fn((_cmd, _args, options) => {
      capturedEnv = options.env;
      setTimeout(() => {
        fakeChild.stdout.emit('data', Buffer.from('INFO: booting backend\n'));
        fakeChild.stdout.emit(
          'data',
          Buffer.from('{"event":"server.ready","host":"127.0.0.1","port":55123,"version":"0.1.0"}\n'),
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

    const syncRes = await manager.syncSecrets({
      asr: null,
      llm_keys: { 'deepseek-1': 'sk-runtime-only' },
      embedding_api_key: null,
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
});
