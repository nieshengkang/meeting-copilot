// @vitest-environment node
// Synthetic Windows paths and process streams only. No user profiles or live applications.
import { EventEmitter } from 'node:events';
import { PassThrough } from 'node:stream';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { prepareRelease, requested, showReleaseHelp } from '../electron/decisionMemoryRelease';

const mock = vi.hoisted(() => ({
  warning: vi.fn(() => 0),
  spawn: vi.fn(),
  root: 'C:\\User\\Roaming',
  links: new Set<string>(),
  aliases: new Set<string>(),
  code: 0,
  frame: '',
}));
const app = { isPackaged: true, getPath: (key: string) =>
  key === 'appData' ? mock.root : mock.root + '\\Meeting Copilot' };
const exe = 'C:\\Program\\Meeting Copilot.exe';
const backend = 'C:\\Program\\resources\\backend\\meeting-copilot-backend.exe';
const dataDir = mock.root + '\\Meeting Copilot\\data';
const cli = ['--enable-j4'];
const env: Record<string,string> = {};

vi.mock('electron', () => ({
  get app() { return app; },
  dialog: { showMessageBoxSync: mock.warning },
}));
vi.mock('node:path', async source => {
  const path = await source<typeof import('node:path')>();
  return { ...path, default: path.win32 };
});
vi.mock('node:fs', async source => ({
  ...await source<typeof import('node:fs')>(),
  existsSync: () => true,
  lstatSync: (file: string) => ({
    isFile: () => true,
    isSymbolicLink: () => mock.aliases.has(file),
    nlink: mock.links.has(file) ? 2 : 1,
  }),
  realpathSync: { native: (file: string) => file },
}));
vi.mock('node:child_process', () => ({ spawn: mock.spawn }));

beforeEach(() => {
  mock.spawn.mockReset().mockImplementation(() => {
    const child = Object.assign(new EventEmitter(), { stdin: new PassThrough() });
    child.stdin.on('data', chunk => { mock.frame = chunk.toString(); });
    child.stdin.on('finish', () => child.emit('close', mock.code));
    return child;
  });
  mock.warning.mockReset().mockReturnValue(0);
  app.isPackaged = true;
  mock.code = 0;
  mock.frame = '';
  mock.links.clear();
  mock.aliases.clear();
  cli.splice(0, cli.length, exe, '--enable-j4');
  for (const key of Object.keys(env)) delete env[key];
  env.APPDATA = mock.root;
  vi.stubGlobal('process', Object.create(process, {
    platform: { value: 'win32' }, arch: { value: 'x64' }, argv: { value: cli },
    execPath: { value: exe }, resourcesPath: { value: 'C:\\Program\\resources' },
    env: { value: env },
  }));
});
afterEach(() => { vi.unstubAllGlobals(); });

it('omits ordinary launch and never grants from dismissal, close, or a help dialog', async () => {
  for (const args of [[], ['--j4-main'], ['--j4-official'], ['--j4-rollback']]) expect(requested(args)).toBe(false);
  expect(requested(['--enable-j4'])).toBe(true);
  expect(requested(['--rollback-j4'])).toBe(true);
  showReleaseHelp(false);
  expect(mock.warning).toHaveBeenCalledWith(expect.objectContaining({ detail: expect.stringContaining('--enable-j4') }));
  for (const choice of [-1, 0, 2]) {
    mock.warning.mockReturnValue(choice);
    await expect(prepareRelease()).resolves.toBeUndefined();
  }
  expect(mock.spawn).not.toHaveBeenCalled();
});

it('requires exact confirmation with visible migration and write limits and preserves the official profile', async () => {
  mock.warning.mockReturnValue(1);
  await expect(prepareRelease()).resolves.toEqual({ dataDir, executable: backend, enabled: true, official: true });
  expect(mock.warning).toHaveBeenCalledWith(expect.objectContaining({
    defaultId: 0, cancelId: 0,
    detail: expect.stringMatching(/内存[\s\S]*v8[\s\S]*v9[\s\S]*旧版[\s\S]*暂停新增确认、修订、重新确认和业务撤回/),
  }));
  expect(mock.spawn).not.toHaveBeenCalled();
});

it.each(['MC_BACKEND_URL','MC_PYTHON_BIN','MC_DATA_DIR','MC_RUNTIME_PROFILE','MC_RENDERER_URL','MC_AUTH_TOKEN','NODE_OPTIONS'])(
  'rejects even empty %s overrides before prompting', async key => {
    env[key] = '';
    await expect(prepareRelease()).rejects.toThrow();
    expect(mock.warning).not.toHaveBeenCalled();
    expect(mock.spawn).not.toHaveBeenCalled();
  },
);

it.each(['--enable-j4','--rollback-j4','--remote-debugging-port=9222','--user-data-dir=D:\\Other','--inspect'])(
  'rejects extra / conflicting switch %s', async arg => {
    cli.push(arg);
    await expect(prepareRelease()).rejects.toThrow();
    expect(mock.warning).not.toHaveBeenCalled();
  },
);

it('requires a packaged app and matching unaliased profile and backend, including WAL and journal', async () => {
  app.isPackaged = false;
  await expect(prepareRelease()).rejects.toThrow();
  app.isPackaged = true;
  env.APPDATA = 'D:\\Other';
  await expect(prepareRelease()).rejects.toThrow();
  env.APPDATA = mock.root;
  mock.aliases.add(dataDir);
  await expect(prepareRelease()).rejects.toThrow();
  mock.aliases.clear();
  for (const file of [backend,...['','-wal','-shm','-journal'].map(s => dataDir + '\\meeting_copilot.db' + s)]) {
    mock.links.add(file);
    await expect(prepareRelease()).rejects.toThrow();
    mock.links.clear();
  }
  expect(mock.warning).not.toHaveBeenCalled();
});

it('checks paths a second time after approval', async () => {
  mock.warning.mockImplementation(() => { mock.links.add(backend); return 1; });
  await expect(prepareRelease()).rejects.toThrow();
  expect(mock.spawn).not.toHaveBeenCalled();
});

it('aborts cancelled rollback without starting the normal backend', async () => {
  cli[1] = '--rollback-j4';
  await expect(prepareRelease()).resolves.toBe('quit');
  expect(mock.warning).toHaveBeenCalledWith(expect.objectContaining({
    defaultId: 0, cancelId: 0, detail: expect.stringMatching(/停止 MCP[\s\S]*没有 J4 业务记录[\s\S]*升级后新增的会议/),
  }));
  expect(mock.spawn).not.toHaveBeenCalled();
});

it.each([0, 2])('locks rollback to the bundled backend, private frame and exit code %i', async code => {
  mock.warning.mockReturnValue(1);
  mock.code = code;
  cli[1] = '--rollback-j4';
  await expect(prepareRelease()).resolves.toBe('quit');
  expect(mock.spawn).toHaveBeenCalledExactlyOnceWith(backend, ['--j4-rollback'], expect.objectContaining({
    windowsHide: true, stdio: ['pipe', 'ignore', 'ignore'], env: {APPDATA: mock.root, MC_DATA_DIR: dataDir},
  }));
  expect(mock.frame).toMatch(/^J4\/1 [a-f0-9]{64}\n$/);
  expect(JSON.stringify([mock.spawn.mock.calls,mock.warning.mock.calls])).not.toContain(mock.frame.slice(5,-1));
  expect(mock.warning).toHaveBeenLastCalledWith(expect.objectContaining({type: code ? 'error' : 'info'}));
});
