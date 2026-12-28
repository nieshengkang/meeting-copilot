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
  candidate?: { executable: string; dataDir: string; enabled: boolean; official?: true };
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
  /**
   * Wave 18 / M18-FE-001: daily rolling file log sink (`<dataDir>/logs/electron-YYYY-MM-DD.log`).
   * Omitted / `null` keeps the legacy in-memory ring buffer only.
   */
  fileLogger?: FileLogSink | null;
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

  const version = typeof record.version === 'string' ? record.version : '1.12.2';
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

/**
 * Redacts secrets from any text that may reach an in-memory log line or a log file
 * (Wave 18 / M18-FE-001). Never write a Token / API key / proxy password to disk:
 *  - the runtime auth token is replaced literally;
 *  - `key=value` / `key: value` pairs for well-known secret names are masked;
 *  - `Bearer <token>` and URL userinfo passwords (`http://user:pass@host`) are masked.
 */
export function sanitizeLogSnippet(text: string, authToken: string): string {
  let sanitized = text;
  if (authToken) {
    sanitized = sanitized.split(authToken).join('***');
  }
  // `Authorization: Basic <base64>` / `Bearer <jwt>`: mask before AND after the key=value
  // pass, because that pass turns `Authorization: Bearer x` into `Authorization: *** x`.
  const maskAuthScheme = (input: string): string =>
    input.replace(/((?:Bearer|Basic)\s+)[A-Za-z0-9._~+/=-]+/gi, '$1***');
  sanitized = maskAuthScheme(sanitized);
  sanitized = sanitized.replace(/([a-z][a-z0-9+.-]*:\/\/[^/\s:@]+:)[^@\s/]+@/gi, '$1***@');
  sanitized = sanitized.replace(
    /((?:api[_-]?key|secret[_-]?key|secret[_-]?id|proxy[_-]?password|password|token|authorization)\s*[:=]\s*["']?)([^\s"',}]+)/gi,
    '$1***',
  );
  return maskAuthScheme(sanitized);
}

const MAX_LOG_RING_LINES = 80;
const MAX_STDERR_SNIPPET_CHARS = 1024;

// ---------------------------------------------------------------------------
// Wave 18 / M18-FE-001 — Electron main-process daily rolling file log
// ---------------------------------------------------------------------------

export const ELECTRON_LOG_FILE_PREFIX = 'electron-';
export const ELECTRON_LOG_RETENTION_DAYS = 7;
export const ELECTRON_LOG_MAX_TOTAL_BYTES = 50 * 1024 * 1024;
const MAX_FILE_LOG_LINE_CHARS = 2048;
const PRUNE_INTERVAL_MS = 60 * 60 * 1000;
const DAY_MS = 24 * 60 * 60 * 1000;

export type MainLogLevel = 'info' | 'warn' | 'error';

export interface FileLogSink {
  write(level: MainLogLevel, message: string, secrets?: readonly string[]): void;
}

export interface ElectronFileLoggerOptions {
  logsDir: string;
  enabled?: boolean;
  now?: () => Date;
  retentionDays?: number;
  maxTotalBytes?: number;
}

/**
 * 与后端 `_parse_optional_bool_env` 同口径解析 `MC_LOG_FILE_ENABLED`：
 * `0` / `false` / `no` / `off`（大小写不敏感、忽略首尾空白）视为关闭，其余（含未设置）为开启。
 */
export function isFileLoggingEnabled(raw: string | undefined): boolean {
  if (raw === undefined) {
    return true;
  }
  const value = raw.trim().toLowerCase();
  return !(value === '0' || value === 'false' || value === 'no' || value === 'off');
}

/** `MC_DATA_DIR/logs` — shared with the backend daily logs (CCR-014). */
export function resolveLogsDir(dataDir: string): string {
  return path.join(dataDir, 'logs');
}

/** Local calendar date `YYYY-MM-DD` used for the daily log file name. */
export function formatLocalDate(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

export function buildElectronLogFileName(date: Date): string {
  return `${ELECTRON_LOG_FILE_PREFIX}${formatLocalDate(date)}.log`;
}

/**
 * Append-only daily log writer for the Electron main process.
 *
 * - One file per local day: `<logsDir>/electron-YYYY-MM-DD.log`.
 * - Keeps the last `retentionDays` days (default 7) and caps the total size of
 *   `electron-*.log` files at `maxTotalBytes` (default 50 MB); oldest files are
 *   removed first. The active file is never deleted: once it alone reaches the
 *   cap, further lines are dropped so the total never exceeds the cap.
 * - Every line is sanitized (`sanitizeLogSnippet` + literal secret replacement)
 *   BEFORE it touches the disk.
 * - Logging failures (read-only directory, disk full) disable the writer instead
 *   of crashing the main process.
 */
export class ElectronFileLogger implements FileLogSink {
  private readonly logsDir: string;
  private readonly now: () => Date;
  private readonly retentionDays: number;
  private readonly maxTotalBytes: number;
  private enabled: boolean;
  private currentDate = '';
  private currentPath = '';
  private currentSize = 0;
  private lastPruneAtMs = 0;
  private droppedLines = 0;

  constructor(options: ElectronFileLoggerOptions) {
    this.logsDir = options.logsDir;
    this.now = options.now ?? (() => new Date());
    this.retentionDays = Math.max(1, options.retentionDays ?? ELECTRON_LOG_RETENTION_DAYS);
    this.maxTotalBytes = Math.max(1024, options.maxTotalBytes ?? ELECTRON_LOG_MAX_TOTAL_BYTES);
    this.enabled = options.enabled !== false && Boolean(options.logsDir);
  }

  get isEnabled(): boolean {
    return this.enabled;
  }

  get filePath(): string {
    return this.currentPath;
  }

  get dropped(): number {
    return this.droppedLines;
  }

  write(level: MainLogLevel, message: string, secrets: readonly string[] = []): void {
    if (!this.enabled) {
      return;
    }
    const now = this.now();
    const dateKey = formatLocalDate(now);
    const line = this.formatLine(now, level, message, secrets);
    if (!line) {
      return;
    }
    const lineBytes = Buffer.byteLength(line, 'utf8');

    try {
      if (dateKey !== this.currentDate) {
        this.currentDate = dateKey;
        this.currentPath = path.join(this.logsDir, buildElectronLogFileName(now));
        this.currentSize = this.readFileSize(this.currentPath);
        this.pruneOldLogs(now);
      } else if (now.getTime() - this.lastPruneAtMs >= PRUNE_INTERVAL_MS) {
        this.pruneOldLogs(now);
      }

      if (this.currentSize + lineBytes > this.maxTotalBytes) {
        this.pruneOldLogs(now);
        if (this.currentSize + lineBytes > this.maxTotalBytes) {
          this.droppedLines += 1;
          return;
        }
      }

      fs.mkdirSync(this.logsDir, { recursive: true });
      fs.appendFileSync(this.currentPath, line, { encoding: 'utf8' });
      this.currentSize += lineBytes;
    } catch {
      // Fail-soft: a read-only / full logs directory must never break the app
      this.enabled = false;
    }
  }

  /**
   * Removes `electron-*.log` files older than the retention window, then trims the
   * oldest remaining files until the total size fits the cap. Returns removed names.
   */
  pruneOldLogs(now: Date = this.now()): string[] {
    this.lastPruneAtMs = now.getTime();
    const removed: string[] = [];
    let entries: fs.Dirent[];
    try {
      entries = fs.readdirSync(this.logsDir, { withFileTypes: true });
    } catch {
      return removed;
    }

    const activeName = path.basename(this.currentPath);
    const files: Array<{ name: string; fullPath: string; date: string; size: number }> = [];
    for (const entry of entries) {
      if (!entry.isFile()) {
        continue;
      }
      const match = /^electron-(\d{4}-\d{2}-\d{2})\.log$/.exec(entry.name);
      if (!match) {
        continue;
      }
      const fullPath = path.join(this.logsDir, entry.name);
      files.push({
        name: entry.name,
        fullPath,
        date: match[1],
        size: this.readFileSize(fullPath),
      });
    }
    files.sort((a, b) => a.date.localeCompare(b.date) || a.name.localeCompare(b.name));

    const cutoff = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    cutoff.setTime(cutoff.getTime() - (this.retentionDays - 1) * DAY_MS);
    const cutoffDate = formatLocalDate(cutoff);

    let total = 0;
    const survivors: typeof files = [];
    for (const file of files) {
      if (file.date < cutoffDate && file.name !== activeName) {
        if (this.removeFile(file.fullPath)) {
          removed.push(file.name);
          continue;
        }
      }
      survivors.push(file);
      total += file.size;
    }

    for (const file of survivors) {
      if (total <= this.maxTotalBytes) {
        break;
      }
      if (file.name === activeName) {
        continue;
      }
      if (this.removeFile(file.fullPath)) {
        removed.push(file.name);
        total -= file.size;
      }
    }

    return removed;
  }

  private formatLine(
    now: Date,
    level: MainLogLevel,
    message: string,
    secrets: readonly string[],
  ): string {
    let sanitized = String(message ?? '').replace(/\r?\n/g, ' ');
    for (const secret of secrets) {
      if (typeof secret === 'string' && secret.length > 0) {
        sanitized = sanitized.split(secret).join('***');
      }
    }
    sanitized = sanitizeLogSnippet(sanitized, '');
    const text = sanitized.slice(0, MAX_FILE_LOG_LINE_CHARS);
    if (!text.trim()) {
      return '';
    }
    return `${now.toISOString()} [${level.toUpperCase()}] ${text}\n`;
  }

  private readFileSize(filePath: string): number {
    try {
      return fs.statSync(filePath).size;
    } catch {
      return 0;
    }
  }

  private removeFile(filePath: string): boolean {
    try {
      fs.unlinkSync(filePath);
      return true;
    } catch {
      return false;
    }
  }
}

export class BackendManager {
  memoryWire?: import('./decisionMemoryWire').Wire;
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
  private readonly fileLogger: FileLogSink | null;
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
    this.fileLogger = options.fileLogger ?? null;
  }

  /** Writes one sanitized line to the main-process file log (never throws). */
  private log(level: MainLogLevel, message: string): void {
    try {
      this.fileLogger?.write(level, message, [this.token, this.options.authToken ?? '']);
    } catch {
      // Logging must never break backend lifecycle handling
    }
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

  /** M21-FE-002: 本实例子进程 PID（仅 managed 子进程；无子进程返回 null，不枚举其他进程）。 */
  getChildPid(): number | null {
    return this.child?.pid ?? null;
  }

  /** M21-FE-002: 本实例后端监听端口（来自 baseUrl；无则 null）。 */
  getListeningPort(): number | null {
    if (!this.baseUrl) {
      return null;
    }
    try {
      const parsed = new URL(this.baseUrl);
      return parsed.port ? Number(parsed.port) : null;
    } catch {
      return null;
    }
  }

  getRecentLogs(): string[] {
    return [...this.recentLogs];
  }

  /** `<MC_DATA_DIR>/logs` — real log directory shared with the backend daily logs. */
  getLogDirectory(): string {
    return resolveLogsDir(this.options.dataDir);
  }

  async start(): Promise<BackendConnectionInfo> {
    this.stopping = false;
    this.error = null;
    this.state = 'starting';
    this.log('info', `Backend start requested (mode=${this.mode}, profile=${this.runtimeProfile})`);
    this.emitChange();

    try {
      if (this.options.candidate && (this.mode !== 'managed' || this.options.authToken)) {
        throw Error('Managed credentials required');
      }
      const info =
        this.mode === 'external' && this.options.externalBackendUrl
          ? await this.connectExternal(this.options.externalBackendUrl)
          : await this.spawnManaged();
      this.log('info', `Backend ready at ${info.baseUrl} (version=${info.version ?? 'unknown'})`);
      return info;
    } catch (err) {
      this.state = 'error';
      this.error = this.options.candidate?.official
        ? '本机决定服务未就绪。请检查磁盘空间，退出 MCP 等程序后重试，或不带参数启动当前版本。请勿直接用旧版打开会议库'
        : this.options.candidate ? 'Managed service unavailable' : err instanceof Error ? err.message : String(err);
      this.log('error', `Backend startup failed: ${this.error}`);
      this.emitChange();
      if (this.options.candidate) throw new Error(this.error);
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
    this.memoryWire = undefined;
    this.stopping = true;
    // M21-FE-002: 记录本实例的诊断三元组（PID / 监听端口 / 会议态由调用方日志并排记录）。
    this.log(
      'info',
      `Backend stop requested (pid=${this.child?.pid ?? 'null'}, port=${this.getListeningPort() ?? 'null'})`,
    );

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
          this.log(
            'warn',
            `Backend stop timeout after ${shutdownTimeoutMs}ms; terminating only this instance tree (pid=${String(proc.pid)})`,
          );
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

    const candidate = this.options.candidate;
    if (candidate && (!launch.isPackagedSidecar || candidate.executable !== launch.command ||
        candidate.dataDir !== this.options.dataDir || this.runtimeProfile !== 'production' ||
        (candidate.official && !candidate.enabled) || launch.args.length !== 1 ||
        launch.args[0] !== (candidate.official ? '--j4-official' : '--j4-candidate') ||
        launch.cwd !== path.dirname(candidate.executable))) throw Error('Invalid managed backend');
    const proc = this.spawnFn(launch.command, launch.args, {
      cwd: launch.cwd,
      env,
      stdio: [candidate ? 'pipe' : 'ignore', 'pipe', 'pipe'],
      windowsHide: true,
    });

    this.child = proc;
    const capability = candidate?.enabled ? crypto.randomBytes(32).toString('hex') : undefined;
    if (candidate) {
      proc.stdin?.on('error', () => { if (this.child === proc) this.memoryWire = undefined; });
      proc.stdin?.end(capability ? 'J4/1 ' + capability + '\n' : '');
    }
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
        if (!candidate) this.recordLogLine('stdout', line);
        handshakeLineConsumer?.(line);
      }

      // Guard against unbounded single-line stdout without newlines
      if (candidate && stdoutLineBuffer.length > 16384) stdoutLineBuffer = '';
      if (stdoutLineBuffer.length > 16384) {
        this.recordLogLine('stdout', stdoutLineBuffer.slice(0, 512));
        stdoutLineBuffer = '';
      }
    });

    proc.stderr?.on('data', (chunk: Buffer | string) => {
      const text = chunk.toString();
      if (candidate) return;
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
      if (capability && handshake.version === '1.15.1' && health.version === handshake.version &&
          this.child === proc && proc.exitCode === null && proc.stdin?.writableFinished) {
        const { createWire } = await import('./decisionMemoryWire');
        this.memoryWire = createWire(handshake.port, this.token, capability,
          () => this.child === proc && proc.exitCode === null && !!this.memoryWire && this.state === 'ready');
      } else if (candidate?.official) {
        throw Error('Official memory handshake failed');
      }
    } catch (err) {
      handshakeLineConsumer = null;
      await this.stop();
      throw err;
    }

    proc.once('exit', (code, signal) => {
      if (this.child === proc) {
        this.memoryWire = undefined;
        this.child = null;
      }
      if (!this.stopping) {
        this.state = 'error';
        this.error = `Python backend exited unexpectedly (code=${String(code)}, signal=${String(signal)})`;
        this.log('error', this.error);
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
    // Wave 18 / M18-FE-001: same sanitized line also goes to the daily file log
    this.log('info', `[backend:${stream}] ${sanitized}`);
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
