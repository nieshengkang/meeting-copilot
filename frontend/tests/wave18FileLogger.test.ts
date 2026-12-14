// @vitest-environment node
import { EventEmitter } from 'node:events';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';
import { PassThrough } from 'node:stream';
import type { ChildProcess } from 'node:child_process';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  BackendManager,
  buildElectronLogFileName,
  ElectronFileLogger,
  formatLocalDate,
  isFileLoggingEnabled,
  resolveLogsDir,
  sanitizeLogSnippet,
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

function listLogFiles(dir: string): string[] {
  return fs
    .readdirSync(dir)
    .filter((name) => name.startsWith('electron-'))
    .sort();
}

describe('Wave 18 main-process daily file log (M18-FE-001)', () => {
  let tmpDir: string;
  let logsDir: string;

  beforeEach(() => {
    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'mc-electron-log-'));
    logsDir = path.join(tmpDir, 'logs');
  });

  afterEach(() => {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  it('resolves <MC_DATA_DIR>/logs and builds electron-YYYY-MM-DD.log names', () => {
    expect(resolveLogsDir(path.join('C:', 'data'))).toBe(path.join('C:', 'data', 'logs'));
    const date = new Date(2026, 11, 14, 9, 55, 26);
    expect(formatLocalDate(date)).toBe('2026-12-14');
    expect(buildElectronLogFileName(date)).toBe('electron-2026-12-14.log');
  });

  it('parses MC_LOG_FILE_ENABLED exactly like the backend (0 / false / no / off)', () => {
    expect(isFileLoggingEnabled(undefined)).toBe(true);
    expect(isFileLoggingEnabled('')).toBe(true);
    expect(isFileLoggingEnabled('true')).toBe(true);
    expect(isFileLoggingEnabled('1')).toBe(true);
    for (const raw of ['false', 'False', 'FALSE', ' false ', '0', 'no', 'NO', 'off', 'Off']) {
      expect(isFileLoggingEnabled(raw)).toBe(false);
    }
  });

  it('writes sanitized lines to the daily file and never persists tokens or keys', () => {
    const now = new Date(2026, 11, 14, 9, 55, 26);
    const logger = new ElectronFileLogger({ logsDir, now: () => now });
    const authToken = 'a'.repeat(64);

    logger.write('info', `Backend ready; MC_AUTH_TOKEN=${authToken}`, [authToken]);
    logger.write('warn', 'ASR config api_key=sk-super-secret-value loaded');
    logger.write('error', 'Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig');
    logger.write('error', 'Authorization: Basic dXNlcjpwYXNzd29yZA==');
    logger.write('info', 'proxy http://corpuser:pa55word@proxy.corp:8080 rejected');
    logger.write('info', 'X-MC-Token: tok_plain_value');
    logger.write('info', `line one\nline two with secret_key: "sk-abc123"`);

    const filePath = path.join(logsDir, 'electron-2026-12-14.log');
    expect(logger.filePath).toBe(filePath);
    const content = fs.readFileSync(filePath, 'utf8');

    expect(content).toContain(`${now.toISOString()} [INFO] Backend ready; MC_AUTH_TOKEN=***`);
    expect(content).toContain('[WARN] ASR config api_key=***');
    expect(content).toContain('[ERROR] Authorization: *** ***');
    expect(content).toContain('http://corpuser:***@proxy.corp:8080');
    expect(content).toContain('X-MC-Token: ***');
    // Newlines are flattened so one log record is always one physical line
    expect(content.trim().split('\n')).toHaveLength(7);

    for (const secret of [
      authToken,
      'sk-super-secret-value',
      'eyJhbGciOiJIUzI1NiJ9.payload.sig',
      'dXNlcjpwYXNzd29yZA==',
      'pa55word',
      'tok_plain_value',
      'sk-abc123',
    ]) {
      expect(content).not.toContain(secret);
    }
  });

  it('rolls to a new file on the next local day', () => {
    let now = new Date(2026, 11, 14, 23, 59, 50);
    const logger = new ElectronFileLogger({ logsDir, now: () => now });

    logger.write('info', 'day one');
    now = new Date(2026, 11, 15, 0, 0, 5);
    logger.write('info', 'day two');

    expect(listLogFiles(logsDir)).toEqual([
      'electron-2026-12-14.log',
      'electron-2026-12-15.log',
    ]);
    expect(fs.readFileSync(path.join(logsDir, 'electron-2026-12-14.log'), 'utf8')).toContain(
      'day one',
    );
    expect(fs.readFileSync(path.join(logsDir, 'electron-2026-12-15.log'), 'utf8')).toContain(
      'day two',
    );
  });

  it('keeps 7 days and deletes older electron-*.log files', () => {
    fs.mkdirSync(logsDir, { recursive: true });
    for (let day = 1; day <= 14; day += 1) {
      const name = `electron-2026-12-${String(day).padStart(2, '0')}.log`;
      fs.writeFileSync(path.join(logsDir, name), `old ${name}\n`);
    }
    // Unrelated files must never be touched
    fs.writeFileSync(path.join(logsDir, 'backend-2026-12-01.log'), 'backend\n');
    fs.writeFileSync(path.join(logsDir, 'notes.txt'), 'keep\n');

    const now = new Date(2026, 11, 14, 10, 0, 0);
    const logger = new ElectronFileLogger({ logsDir, now: () => now });
    logger.write('info', 'today');

    expect(listLogFiles(logsDir)).toEqual([
      'electron-2026-12-08.log',
      'electron-2026-12-09.log',
      'electron-2026-12-10.log',
      'electron-2026-12-11.log',
      'electron-2026-12-12.log',
      'electron-2026-12-13.log',
      'electron-2026-12-14.log',
    ]);
    expect(fs.existsSync(path.join(logsDir, 'backend-2026-12-01.log'))).toBe(true);
    expect(fs.existsSync(path.join(logsDir, 'notes.txt'))).toBe(true);
  });

  it('enforces the total size cap by deleting the oldest files first', () => {
    fs.mkdirSync(logsDir, { recursive: true });
    const filler = 'x'.repeat(900);
    for (const day of ['10', '11', '12', '13']) {
      fs.writeFileSync(path.join(logsDir, `electron-2026-12-${day}.log`), filler);
    }

    const now = new Date(2026, 11, 14, 10, 0, 0);
    const logger = new ElectronFileLogger({
      logsDir,
      now: () => now,
      maxTotalBytes: 2048,
    });
    logger.write('info', 'today');

    const remaining = listLogFiles(logsDir);
    expect(remaining).toContain('electron-2026-12-14.log');
    expect(remaining).not.toContain('electron-2026-12-10.log');
    const total = remaining.reduce(
      (sum, name) => sum + fs.statSync(path.join(logsDir, name)).size,
      0,
    );
    expect(total).toBeLessThanOrEqual(2048);
  });

  it('drops new lines instead of exceeding the cap once the active file alone is full', () => {
    fs.mkdirSync(logsDir, { recursive: true });
    const activePath = path.join(logsDir, 'electron-2026-12-14.log');
    fs.writeFileSync(activePath, 'y'.repeat(2048));
    const before = fs.readFileSync(activePath, 'utf8');

    const now = new Date(2026, 11, 14, 10, 0, 0);
    const logger = new ElectronFileLogger({
      logsDir,
      now: () => now,
      maxTotalBytes: 2048,
    });
    logger.write('info', 'this line must be dropped');

    expect(fs.readFileSync(activePath, 'utf8')).toBe(before);
    expect(logger.dropped).toBe(1);
  });

  it('writes nothing when disabled and fails soft on an unwritable directory', () => {
    const disabled = new ElectronFileLogger({
      logsDir,
      enabled: false,
      now: () => new Date(2026, 11, 14),
    });
    disabled.write('info', 'must not be written');
    expect(fs.existsSync(logsDir)).toBe(false);

    const blocked = new ElectronFileLogger({
      // A regular file where the logs directory should be makes mkdir/append fail
      logsDir: path.join(tmpDir, 'not-a-dir'),
      now: () => new Date(2026, 11, 14),
    });
    fs.writeFileSync(path.join(tmpDir, 'not-a-dir'), 'file');
    expect(() => blocked.write('info', 'boom')).not.toThrow();
    expect(blocked.isEnabled).toBe(false);
  });

  it('keeps the sanitization contract of sanitizeLogSnippet', () => {
    expect(sanitizeLogSnippet('token=abc123 other=1', '')).toBe('token=*** other=1');
    expect(sanitizeLogSnippet('raw abc123 here', 'abc123')).toBe('raw *** here');
    expect(sanitizeLogSnippet('secret_id: "AKID-1"', '')).toBe('secret_id: "***"');
  });
});

describe('Wave 18 BackendManager file logging (M18-FE-001)', () => {
  let tmpDir: string;

  beforeEach(() => {
    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'mc-backend-log-'));
  });

  afterEach(() => {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  it('mirrors sanitized backend stdout/stderr into the daily file and keeps the ring buffer', async () => {
    const fakeChild = new FakeChildProcess();
    const spawnMock: SpawnLike = vi.fn(() => {
      setTimeout(() => {
        fakeChild.stdout.write('INFO: booting backend\n');
        fakeChild.stdout.write(
          '{"event":"server.ready","host":"127.0.0.1","port":55190,"version":"1.11.0"}\n',
        );
      }, 5);
      return fakeChild as unknown as ChildProcess;
    });
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify({ status: 'ok', version: '1.11.0', uptime_ms: 1 }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    const logger = new ElectronFileLogger({ logsDir: resolveLogsDir(tmpDir) });

    const manager = new BackendManager({
      dataDir: tmpDir,
      spawnFn: spawnMock,
      fetchFn: fetchMock,
      readyTimeoutMs: 2000,
      healthTimeoutMs: 2000,
      fileLogger: logger,
    });

    const conn = await manager.start();
    expect(conn.state).toBe('ready');
    expect(manager.getLogDirectory()).toBe(path.join(tmpDir, 'logs'));

    fakeChild.stdout.write(`WARN token=${conn.token} api_key=sk-leak-me\n`);
    fakeChild.stderr.write(`ERROR failed with X-MC-Token: ${conn.token}\n`);
    await new Promise((resolve) => setTimeout(resolve, 20));
    await manager.stop();

    // In-memory ring buffer is retained
    const ring = manager.getRecentLogs();
    expect(ring.length).toBeGreaterThan(0);
    expect(ring.length).toBeLessThanOrEqual(80);

    const logPath = path.join(tmpDir, 'logs', buildElectronLogFileName(new Date()));
    const content = fs.readFileSync(logPath, 'utf8');
    expect(content).toContain('[backend:stdout] INFO: booting backend');
    expect(content).toContain('Backend ready at http://127.0.0.1:55190');
    expect(content).toContain('[backend:stderr]');
    expect(content).not.toContain(conn.token);
    expect(content).not.toContain('sk-leak-me');
    for (const line of ring) {
      expect(line).not.toContain(conn.token);
    }
  });
});
