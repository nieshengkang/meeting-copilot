import { spawn, type ChildProcess, type SpawnOptions } from 'node:child_process';
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import type {
  BackendConnectionInfo,
  BackendLifecycleState,
  BackendMode,
  HealthCheckResponse,
  RuntimeSecretsPayload,
  RuntimeSecretsSyncResponse,
  ServerReadyHandshake,
} from './types';

export type SpawnLike = (
  command: string,
  args: readonly string[],
  options: SpawnOptions,
) => ChildProcess;

export type FetchLike = typeof fetch;

export interface BackendManagerOptions {
  dataDir: string;
  pythonBin?: string;
  backendCwd?: string;
  backendArgs?: string[];
  logLevel?: string;
  externalBackendUrl?: string;
  authToken?: string;
  readyTimeoutMs?: number;
  healthTimeoutMs?: number;
  shutdownTimeoutMs?: number;
  spawnFn?: SpawnLike;
  fetchFn?: FetchLike;
}

const LOOPBACK_HOSTS = new Set(['127.0.0.1', 'localhost']);

/**
 * Generates a high-entropy random token (>= 32 bytes / 256 bits).
 */
export function generateAuthToken(byteLength = 32): string {
  const safeBytes = Math.max(32, byteLength);
  return crypto.randomBytes(safeBytes).toString('hex');
}

/**
 * Validates that a URL targets loopback only (127.0.0.1 or localhost).
 */
export function assertLoopbackUrl(rawUrl: string): URL {
  let parsed: URL;
  try {
    parsed = new URL(rawUrl);
  } catch {
    throw new Error(`Invalid backend URL: ${rawUrl}`);
  }

  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    throw new Error(`Unsupported backend URL protocol: ${parsed.protocol}`);
  }

  if (!LOOPBACK_HOSTS.has(parsed.hostname)) {
    throw new Error(
      `Security violation: backend URL must target loopback (127.0.0.1/localhost), got "${parsed.hostname}".`,
    );
  }

  return parsed;
}

/**
 * Parses a single stdout line for the Contract 01 `server.ready` JSON handshake.
 */
export function parseServerReadyLine(line: string): ServerReadyHandshake | null {
  const trimmed = line.trim();
  if (!trimmed.startsWith('{') || !trimmed.endsWith('}')) {
    return null;
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(trimmed);
  } catch {
    return null;
  }

  if (!parsed || typeof parsed !== 'object') {
    return null;
  }

  const record = parsed as Record<string, unknown>;
  if (record.event !== 'server.ready') {
    return null;
  }

  if (record.host !== '127.0.0.1') {
    throw new Error(
      `Security violation: backend announced non-loopback host "${String(record.host)}".`,
    );
  }

  if (
    typeof record.port !== 'number' ||
    !Number.isInteger(record.port) ||
    record.port < 1 ||
    record.port > 65535
  ) {
    throw new Error(`Invalid backend port in server.ready handshake: ${String(record.port)}`);
  }

  const version = typeof record.version === 'string' ? record.version : '0.1.0';
  return {
    event: 'server.ready',
    host: '127.0.0.1',
    port: record.port,
    version,
  };
}

export function toWsUrl(baseUrl: string): string {
  const parsed = new URL(baseUrl);
  const wsProtocol = parsed.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${wsProtocol}//${parsed.host}/ws/events`;
}

export class BackendManager {
  private readonly options: BackendManagerOptions;
  private readonly spawnFn: SpawnLike;
  private readonly fetchFn: FetchLike;
  private readonly mode: BackendMode;
  private token: string;
  private baseUrl = '';
  private wsUrl = '';
  private state: BackendLifecycleState = 'stopped';
  private version: string | null = null;
  private error: string | null = null;
  private child: ChildProcess | null = null;
  private stopping = false;
  private readonly listeners = new Set<(info: BackendConnectionInfo) => void>();

  constructor(options: BackendManagerOptions) {
    this.options = options;
    this.spawnFn = options.spawnFn ?? spawn;
    this.fetchFn = options.fetchFn ?? fetch;
    this.mode = options.externalBackendUrl ? 'external' : 'managed';
    this.token = options.authToken && options.authToken.length >= 32
      ? options.authToken
      : generateAuthToken(32);
  }

  onChange(listener: (info: BackendConnectionInfo) => void): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  getConnectionInfo(): BackendConnectionInfo {
    return {
      baseUrl: this.baseUrl,
      wsUrl: this.wsUrl,
      token: this.token,
      mode: this.mode,
      state: this.state,
      version: this.version,
      error: this.error,
    };
  }

  async start(): Promise<BackendConnectionInfo> {
    this.stopping = false;
    this.error = null;
    this.state = 'starting';
    this.emitChange();

    try {
      if (this.mode === 'external' && this.options.externalBackendUrl) {
        return await this.connectExternal(this.options.externalBackendUrl);
      }
      return await this.spawnManaged();
    } catch (err) {
      this.state = 'error';
      this.error = err instanceof Error ? err.message : String(err);
      this.emitChange();
      throw err;
    }
  }

  async restart(): Promise<BackendConnectionInfo> {
    await this.stop();
    if (this.mode === 'managed' && !this.options.authToken) {
      this.token = generateAuthToken(32);
    }
    return this.start();
  }

  async syncSecrets(payload: RuntimeSecretsPayload): Promise<RuntimeSecretsSyncResponse> {
    if (this.state !== 'ready' || !this.baseUrl) {
      throw new Error('Cannot sync secrets before backend is ready.');
    }

    const response = await this.fetchFn(`${this.baseUrl}/api/v1/runtime/secrets`, {
      method: 'PUT',
      headers: {
        'Content-Type': 'application/json',
        'X-MC-Token': this.token,
      },
      body: JSON.stringify(payload),
    });

    if (!response.ok) {
      let detail = `HTTP ${response.status}`;
      try {
        const body = (await response.json()) as { error?: { code?: string; message?: string } };
        if (body.error?.message) {
          detail = `${body.error.code ?? response.status}: ${body.error.message}`;
        }
      } catch {
        // ignore JSON parse failure on non-JSON error
      }
      throw new Error(`Failed to sync runtime secrets (${detail})`);
    }

    return (await response.json()) as RuntimeSecretsSyncResponse;
  }

  async stop(): Promise<void> {
    this.stopping = true;

    if (!this.child) {
      this.state = 'stopped';
      this.emitChange();
      return;
    }

    const proc = this.child;
    this.child = null;

    if (proc.exitCode !== null || proc.killed) {
      this.state = 'stopped';
      this.emitChange();
      return;
    }

    const shutdownTimeoutMs = this.options.shutdownTimeoutMs ?? 3000;

    await new Promise<void>((resolve) => {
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
        proc.kill('SIGTERM');
      } catch {
        done();
        return;
      }

      const timer = setTimeout(() => {
        if (proc.exitCode === null) {
          if (process.platform === 'win32' && proc.pid) {
            try {
              const killer = this.spawnFn('taskkill', ['/pid', String(proc.pid), '/T', '/F'], {
                stdio: 'ignore',
                windowsHide: true,
              });
              killer.once('exit', done);
              killer.once('error', done);
              return;
            } catch {
              // fallback to SIGKILL below
            }
          }
          try {
            proc.kill('SIGKILL');
          } catch {
            // ignore
          }
        }
        done();
      }, shutdownTimeoutMs);
    });

    this.state = 'stopped';
    this.emitChange();
  }

  private async connectExternal(rawUrl: string): Promise<BackendConnectionInfo> {
    const parsed = assertLoopbackUrl(rawUrl);
    const normalizedBase = `${parsed.protocol}//${parsed.host}`;

    if (this.options.authToken) {
      this.token = this.options.authToken;
    }

    const health = await this.verifyHealth(normalizedBase);
    this.baseUrl = normalizedBase;
    this.wsUrl = toWsUrl(normalizedBase);
    this.version = health.version;
    this.state = 'ready';
    this.error = null;
    this.emitChange();
    return this.getConnectionInfo();
  }

  private async spawnManaged(): Promise<BackendConnectionInfo> {
    fs.mkdirSync(this.options.dataDir, { recursive: true });

    const pythonBin = this.options.pythonBin ?? process.env.MC_PYTHON_BIN ?? 'python';
    const backendArgs = this.options.backendArgs ?? ['-u', '-m', 'app.main'];
    const backendCwd =
      this.options.backendCwd ??
      process.env.MC_BACKEND_CWD ??
      path.resolve(__dirname, '..', '..', 'backend');

    const env: NodeJS.ProcessEnv = {
      ...process.env,
      MC_HOST: '127.0.0.1',
      MC_PORT: '0',
      MC_AUTH_TOKEN: this.token,
      MC_DATA_DIR: this.options.dataDir,
      MC_LOG_LEVEL: this.options.logLevel ?? process.env.MC_LOG_LEVEL ?? 'INFO',
      PYTHONUNBUFFERED: '1',
    };

    const proc = this.spawnFn(pythonBin, backendArgs, {
      cwd: backendCwd,
      env,
      stdio: ['ignore', 'pipe', 'pipe'],
      windowsHide: true,
    });

    this.child = proc;

    const handshake = await this.waitForServerReady(proc, this.options.readyTimeoutMs ?? 15000);
    const baseUrl = `http://${handshake.host}:${handshake.port}`;
    const health = await this.verifyHealth(baseUrl);

    proc.once('exit', (code, signal) => {
      if (this.child === proc) {
        this.child = null;
      }
      if (!this.stopping) {
        this.state = 'error';
        this.error = `Python backend exited unexpectedly (code=${String(code)}, signal=${String(signal)})`;
        this.emitChange();
      }
    });

    this.baseUrl = baseUrl;
    this.wsUrl = toWsUrl(baseUrl);
    this.version = health.version || handshake.version;
    this.state = 'ready';
    this.error = null;
    this.emitChange();
    return this.getConnectionInfo();
  }

  private waitForServerReady(
    proc: ChildProcess,
    timeoutMs: number,
  ): Promise<ServerReadyHandshake> {
    return new Promise((resolve, reject) => {
      let stdoutBuffer = '';
      let stderrSnippet = '';
      let settled = false;

      const cleanup = () => {
        clearTimeout(timer);
        proc.stdout?.off('data', onStdout);
        proc.stderr?.off('data', onStderr);
        proc.off('error', onError);
        proc.off('exit', onExit);
      };

      const fail = (err: Error) => {
        if (!settled) {
          settled = true;
          cleanup();
          reject(err);
        }
      };

      const succeed = (handshake: ServerReadyHandshake) => {
        if (!settled) {
          settled = true;
          cleanup();
          resolve(handshake);
        }
      };

      const onStdout = (chunk: Buffer | string) => {
        stdoutBuffer += chunk.toString();
        const lines = stdoutBuffer.split(/\r?\n/);
        stdoutBuffer = lines.pop() ?? '';

        for (const line of lines) {
          try {
            const handshake = parseServerReadyLine(line);
            if (handshake) {
              succeed(handshake);
              return;
            }
          } catch (err) {
            fail(err instanceof Error ? err : new Error(String(err)));
            return;
          }
        }
      };

      const onStderr = (chunk: Buffer | string) => {
        const text = chunk.toString();
        stderrSnippet = `${stderrSnippet}${text}`.slice(-1024);
      };

      const onError = (err: Error) => {
        fail(new Error(`Failed to spawn Python backend: ${err.message}`));
      };

      const onExit = (code: number | null, signal: NodeJS.Signals | null) => {
        const detail = stderrSnippet.trim() ? ` | stderr: ${stderrSnippet.trim()}` : '';
        fail(
          new Error(
            `Python backend exited before server.ready (code=${String(code)}, signal=${String(signal)})${detail}`,
          ),
        );
      };

      const timer = setTimeout(() => {
        fail(new Error(`Timed out waiting for Python backend server.ready after ${timeoutMs}ms`));
      }, timeoutMs);

      proc.stdout?.on('data', onStdout);
      proc.stderr?.on('data', onStderr);
      proc.once('error', onError);
      proc.once('exit', onExit);
    });
  }

  private async verifyHealth(baseUrl: string): Promise<HealthCheckResponse> {
    const deadline = Date.now() + (this.options.healthTimeoutMs ?? 5000);
    let lastError = 'unknown error';

    while (Date.now() <= deadline) {
      try {
        const response = await this.fetchFn(`${baseUrl}/api/v1/health`, {
          method: 'GET',
        });
        if (response.ok) {
          const data = (await response.json()) as HealthCheckResponse;
          if (data.status === 'ok') {
            return data;
          }
          lastError = `unexpected health status: ${String(data.status)}`;
        } else {
          lastError = `HTTP ${response.status}`;
        }
      } catch (err) {
        lastError = err instanceof Error ? err.message : String(err);
      }

      if (Date.now() + 150 > deadline) {
        break;
      }
      await new Promise((r) => setTimeout(r, 150));
    }

    throw new Error(`Backend health check failed (${baseUrl}/api/v1/health): ${lastError}`);
  }

  private emitChange(): void {
    const snapshot = this.getConnectionInfo();
    for (const listener of this.listeners) {
      listener(snapshot);
    }
  }
}
