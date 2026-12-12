import { spawn, type ChildProcess, type SpawnOptions } from 'node:child_process';
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import type {
  BackendConnectionInfo,
  BackendLifecycleState,
  BackendMode,
  HealthCheckResponse,
  RuntimeProfile,
  RuntimeSecretsPayload,
  RuntimeSecretsSyncResponse,
  ServerReadyHandshake,
  SystemProxyInfo,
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
  packagedExecutable?: string;
  backendCwd?: string;
  backendArgs?: string[];
  logLevel?: string;
  runtimeProfile?: RuntimeProfile;
  externalBackendUrl?: string;
  authToken?: string;
  readyTimeoutMs?: number;
  healthTimeoutMs?: number;
  shutdownTimeoutMs?: number;
  spawnFn?: SpawnLike;
  fetchFn?: FetchLike;
  resolveSystemProxy?: () => Promise<SystemProxyInfo>;
}

export interface ResolvedBackendLaunch {
  command: string;
  args: string[];
  cwd: string;
  isPackagedSidecar: boolean;
}

/**
 * Resolves whether to launch the bundled Windows sidecar executable (packaged app)
 * or an explicit/dev Python interpreter (`python -u -m app.main`).
 */
export function resolveBackendLaunchConfig(
  options: Pick<
    BackendManagerOptions,
    'pythonBin' | 'packagedExecutable' | 'backendArgs' | 'backendCwd'
  >,
  env: NodeJS.ProcessEnv = process.env,
  baseDir: string = __dirname,
  existsSyncFn: (target: string) => boolean = fs.existsSync,
): ResolvedBackendLaunch {
  const explicitCwd = options.backendCwd?.trim() || env.MC_BACKEND_CWD?.trim() || '';
  const explicitPython = options.pythonBin?.trim() || env.MC_PYTHON_BIN?.trim() || '';
  if (explicitPython) {
    return {
      command: explicitPython,
      args: options.backendArgs ?? ['-u', '-m', 'app.main'],
      cwd: explicitCwd || path.resolve(baseDir, '..', '..', 'backend'),
      isPackagedSidecar: false,
    };
  }

  const packagedExe = options.packagedExecutable?.trim() || '';
  if (packagedExe) {
    if (!existsSyncFn(packagedExe)) {
      throw new Error(
        `Packaged backend executable not found at "${packagedExe}". Please reinstall Meeting Copilot or set MC_PYTHON_BIN.`,
      );
    }
    return {
      command: packagedExe,
      args: options.backendArgs ?? [],
      cwd: options.backendCwd?.trim() || path.dirname(packagedExe),
      isPackagedSidecar: true,
    };
  }

  return {
    command: 'python',
    args: options.backendArgs ?? ['-u', '-m', 'app.main'],
    cwd: explicitCwd || path.resolve(baseDir, '..', '..', 'backend'),
    isPackagedSidecar: false,
  };
}

const LOOPBACK_HOSTS = new Set(['127.0.0.1', 'localhost']);
export const AMBIENT_PROXY_ENV_KEYS = [
  'HTTP_PROXY',
  'HTTPS_PROXY',
  'ALL_PROXY',
  'NO_PROXY',
  'http_proxy',
  'https_proxy',
  'all_proxy',
  'no_proxy',
  'MC_SYSTEM_PROXY_STATE',
  'MC_SYSTEM_PROXY_URL',
] as const;

function emptySystemProxyInfo(): SystemProxyInfo {
  return {
    state: 'unavailable',
    proxyUrl: null,
    raw: '',
    source: 'none',
    message: '未启用 Electron 系统代理解析',
  };
}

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

  const version = typeof record.version === 'string' ? record.version : '1.10.0';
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

/**
 * Safely merges existing NO_PROXY / no_proxy entries with loopback hosts
 * so Windows system/corporate proxies never intercept 127.0.0.1 / localhost traffic.
 */
export function mergeNoProxyEnv(...existingValues: Array<string | undefined>): string {
  const seen = new Set<string>();
  const result: string[] = [];

  const addToken = (raw: string) => {
    const trimmed = raw.trim();
    if (!trimmed) return;
    const key = trimmed.toLowerCase();
    if (!seen.has(key)) {
      seen.add(key);
      result.push(key === 'localhost' ? 'localhost' : trimmed);
    }
  };

  for (const val of existingValues) {
    if (!val) continue;
    for (const part of val.split(',')) {
      addToken(part);
    }
  }

  addToken('127.0.0.1');
  addToken('localhost');

  return result.join(',');
}

function sanitizeLogSnippet(text: string, authToken: string): string {
  let sanitized = text;
  if (authToken) {
    sanitized = sanitized.split(authToken).join('***');
  }
  return sanitized.replace(
    /((?:api[_-]?key|secret[_-]?key|secret[_-]?id|proxy[_-]?password|password|token|authorization)\s*[:=]\s*["']?)([^\s"',}]+)/gi,
    '$1***',
  );
}

const MAX_LOG_RING_LINES = 80;
const MAX_STDERR_SNIPPET_CHARS = 1024;

export class BackendManager {
  private readonly options: BackendManagerOptions;
  private readonly spawnFn: SpawnLike;
  private readonly fetchFn: FetchLike;
  private readonly mode: BackendMode;
  private readonly runtimeProfile: RuntimeProfile;
  private token: string;
  private baseUrl = '';
  private wsUrl = '';
  private state: BackendLifecycleState = 'stopped';
  private version: string | null = null;
  private error: string | null = null;
  private child: ChildProcess | null = null;
  private stopping = false;
  private recentLogs: string[] = [];
  private readonly listeners = new Set<(info: BackendConnectionInfo) => void>();

  constructor(options: BackendManagerOptions) {
    this.options = options;
    this.spawnFn = options.spawnFn ?? spawn;
    this.fetchFn = options.fetchFn ?? fetch;
    this.mode = options.externalBackendUrl ? 'external' : 'managed';
    const rawProfile = (options.runtimeProfile ?? process.env.MC_RUNTIME_PROFILE ?? '')
      .trim()
      .toLowerCase();
    this.runtimeProfile = rawProfile === 'production' ? 'production' : 'development';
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
      runtimeProfile: this.runtimeProfile,
      state: this.state,
      version: this.version,
      error: this.error,
    };
  }

  getRecentLogs(): string[] {
    return [...this.recentLogs];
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

  async getSettings(): Promise<Record<string, unknown>> {
    if (this.state !== 'ready' || !this.baseUrl) {
      throw new Error('本地引擎尚未就绪，无法读取当前系统设置');
    }

    const response = await this.fetchFn(`${this.baseUrl}/api/v1/settings`, {
      method: 'GET',
      headers: {
        'X-MC-Token': this.token,
      },
    });

    if (!response.ok) {
      let detail = `HTTP ${response.status}`;
      try {
        const body = (await response.json()) as { error?: { code?: string; message?: string } };
        if (body.error?.message) {
          detail = `${body.error.code ?? response.status}: ${body.error.message}`;
        }
      } catch {
        // ignore JSON parse failure
      }
      throw new Error(`读取本地系统设置失败（${detail}）`);
    }

    return (await response.json()) as Record<string, unknown>;
  }

  async updateSettings(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    if (this.state !== 'ready' || !this.baseUrl) {
      throw new Error('本地引擎尚未就绪，无法保存导入的系统设置');
    }

    const response = await this.fetchFn(`${this.baseUrl}/api/v1/settings`, {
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
        // ignore JSON parse failure
      }
      throw new Error(`写入导入的系统设置失败（${detail}）`);
    }

    return (await response.json()) as Record<string, unknown>;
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

    const launch = resolveBackendLaunchConfig(this.options, process.env, __dirname);
    const systemProxy = this.options.resolveSystemProxy
      ? await this.options.resolveSystemProxy().catch(() => emptySystemProxyInfo())
      : emptySystemProxyInfo();
    const mergedNoProxy = mergeNoProxyEnv(undefined, undefined);

    const env: NodeJS.ProcessEnv = {
      ...process.env,
      MC_HOST: '127.0.0.1',
      MC_PORT: '0',
      MC_AUTH_TOKEN: this.token,
      MC_DATA_DIR: this.options.dataDir,
      MC_LOG_LEVEL: this.options.logLevel ?? process.env.MC_LOG_LEVEL ?? 'INFO',
      MC_RUNTIME_PROFILE: this.runtimeProfile,
      NO_PROXY: mergedNoProxy,
      no_proxy: mergedNoProxy,
      PYTHONUNBUFFERED: '1',
      PYTHONUTF8: '1',
      PYTHONIOENCODING: 'utf-8',
    };
    for (const key of AMBIENT_PROXY_ENV_KEYS) {
      delete env[key];
    }
    env.NO_PROXY = mergedNoProxy;
    env.no_proxy = mergedNoProxy;
    env.MC_SYSTEM_PROXY_STATE = systemProxy.state;
    if (systemProxy.state === 'proxy' && systemProxy.proxyUrl) {
      env.MC_SYSTEM_PROXY_URL = systemProxy.proxyUrl;
    }

    const proc = this.spawnFn(launch.command, launch.args, {
      cwd: launch.cwd,
      env,
      stdio: ['ignore', 'pipe', 'pipe'],
      windowsHide: true,
    });

    this.child = proc;
    this.recentLogs = [];

    // Attach permanent lifetime stdout/stderr drain listeners immediately so Windows
    // pipe buffers (4KB) never stall/deadlock the Python subprocess after server.ready.
    let stdoutLineBuffer = '';
    let stderrSnippet = '';
    let handshakeLineConsumer: ((line: string) => void) | null = null;

    proc.stdout?.on('data', (chunk: Buffer | string) => {
      const text = chunk.toString();
      stdoutLineBuffer += text;
      const lines = stdoutLineBuffer.split(/\r?\n/);
      stdoutLineBuffer = lines.pop() ?? '';

      for (const line of lines) {
        this.recordLogLine('stdout', line);
        handshakeLineConsumer?.(line);
      }

      // Guard against unbounded single-line stdout without newlines
      if (stdoutLineBuffer.length > 16384) {
        this.recordLogLine('stdout', stdoutLineBuffer.slice(0, 512));
        stdoutLineBuffer = '';
      }
    });

    proc.stderr?.on('data', (chunk: Buffer | string) => {
      const text = chunk.toString();
      stderrSnippet = `${stderrSnippet}${text}`.slice(-MAX_STDERR_SNIPPET_CHARS);
      for (const line of text.split(/\r?\n/)) {
        if (line.trim()) {
          this.recordLogLine('stderr', line);
        }
      }
    });

    let handshake: ServerReadyHandshake;
    let health: HealthCheckResponse;
    try {
      handshake = await this.waitForServerReady(
        proc,
        this.options.readyTimeoutMs ?? (launch.isPackagedSidecar ? 30000 : 15000),
        (consumer) => {
          handshakeLineConsumer = consumer;
        },
        () => stderrSnippet,
      );
      const baseUrl = `http://${handshake.host}:${handshake.port}`;
      health = await this.verifyHealth(baseUrl);

      this.baseUrl = baseUrl;
      this.wsUrl = toWsUrl(baseUrl);
      this.version = health.version || handshake.version;
    } catch (err) {
      handshakeLineConsumer = null;
      await this.stop();
      throw err;
    }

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

    this.state = 'ready';
    this.error = null;
    this.emitChange();
    return this.getConnectionInfo();
  }

  private recordLogLine(stream: 'stdout' | 'stderr', line: string): void {
    const trimmed = line.trim();
    if (!trimmed) return;
    const sanitized = sanitizeLogSnippet(trimmed, this.token).slice(0, 512);
    this.recentLogs.push(`[${stream}] ${sanitized}`);
    if (this.recentLogs.length > MAX_LOG_RING_LINES) {
      this.recentLogs.shift();
    }
  }

  private waitForServerReady(
    proc: ChildProcess,
    timeoutMs: number,
    registerLineConsumer: (consumer: ((line: string) => void) | null) => void,
    getStderrSnippet: () => string,
  ): Promise<ServerReadyHandshake> {
    return new Promise((resolve, reject) => {
      let settled = false;

      const cleanup = () => {
        clearTimeout(timer);
        registerLineConsumer(null);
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

      registerLineConsumer((line: string) => {
        try {
          const handshake = parseServerReadyLine(line);
          if (handshake) {
            succeed(handshake);
          }
        } catch (err) {
          fail(err instanceof Error ? err : new Error(String(err)));
        }
      });

      const onError = (err: Error) => {
        fail(new Error(`Failed to spawn Python backend: ${err.message}`));
      };

      const onExit = (code: number | null, signal: NodeJS.Signals | null) => {
        const stderr = sanitizeLogSnippet(getStderrSnippet().trim(), this.token);
        const detail = stderr ? ` | stderr: ${stderr}` : '';
        fail(
          new Error(
            `Python backend exited before server.ready (code=${String(code)}, signal=${String(signal)})${detail}`,
          ),
        );
      };

      const timer = setTimeout(() => {
        fail(new Error(`Timed out waiting for Python backend server.ready after ${timeoutMs}ms`));
      }, timeoutMs);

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
