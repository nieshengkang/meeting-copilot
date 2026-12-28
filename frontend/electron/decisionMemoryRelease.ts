import { app, dialog } from 'electron';
import { spawn } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { lstatSync } from 'node:fs';
import path from 'node:path';
import { localOnly } from './decisionMemoryDesktop';

type Official = { dataDir: string; executable: string; enabled: true; official: true };
export const J4_WAIT_MS = 600_000;

export function requested(args: string[]) {
  return args.some(arg => /^--(enable|rollback)-j4(?:=|$)/i.test(arg));
}

function checkedPaths(): Official {
  // Reject all extra command-line switches, including Electron profile/debug overrides.
  if (!app.isPackaged || process.platform !== 'win32' || process.arch !== 'x64' ||
    process.argv.length !== 2 || !['--enable-j4', '--rollback-j4'].includes(process.argv[1]) ||
    ['MC_BACKEND_URL', 'MC_AUTH_TOKEN', 'MC_BACKEND_CWD', 'MC_PYTHON_BIN', 'MC_RENDERER_URL',
      'MC_DATA_DIR', 'MC_RUNTIME_PROFILE', 'NODE_OPTIONS', 'ELECTRON_RUN_AS_NODE']
      .some(k => process.env[k] !== undefined)) throw Error('Standard packaged launch required');
  const roaming = process.env.APPDATA;
  if (!roaming || !path.isAbsolute(roaming) || localOnly(roaming) !== app.getPath('appData')) {
    throw Error('Invalid Windows data root');
  }
  const profile = localOnly(path.join(roaming, 'Meeting Copilot'));
  if (profile !== app.getPath('userData')) throw Error('Default profile required');
  const dataDir = localOnly(path.join(profile, 'data'));
  const executable = localOnly(path.join(process.resourcesPath, 'backend', 'meeting-copilot-backend.exe'));
  for (const suffix of ['', '-wal', '-shm', '-journal']) {
    const db = localOnly(path.join(dataDir, 'meeting_copilot.db' + suffix));
    const file = lstatSync(db, { throwIfNoEntry: false });
    if (file && (!file.isFile() || file.nlink !== 1)) throw Error('Invalid database');
  }
  const binary = lstatSync(executable);
  if (!binary.isFile() || binary.nlink !== 1) throw Error('Invalid backend');
  return { dataDir, executable, enabled: true, official: true };
}

async function rollback({ dataDir, executable }: Official) {
  // Remain the sole desktop instance until the offline transaction finishes. Neither
  // stdout nor stderr is a trusted source of success or safe to include in diagnostics.
  return new Promise<boolean>((resolve) => {
    const proc = spawn(executable, ['--j4-rollback'], {
      cwd: path.dirname(executable), windowsHide: true, stdio: ['pipe', 'ignore', 'ignore'],
      env: { ...process.env, MC_DATA_DIR: dataDir },
    });
    let failed = false;
    proc.once('error', () => { failed = true; });
    proc.stdin.once('error', () => { failed = true; });
    proc.once('close', code => resolve(!failed && code === 0 && proc.stdin.writableFinished));
    proc.stdin.end('J4/1 ' + randomBytes(32).toString('hex') + '\n');
  });
}

/** Only called after the single-instance lock, before any windows, secrets or backend. */
export async function prepareRelease(): Promise<Official | 'quit' | undefined> {
  const target = checkedPaths();
  const undo = process.argv[1] === '--rollback-j4';
  const answer = dialog.showMessageBoxSync({
    type: 'warning', title: 'Meeting Copilot · 本机决定',
    message: undo ? '将本机会议库回退到 v8？' : '本次启动启用 J4 本机决定？',
    detail: [
      '请先停止 MCP 和其他使用此会议库的程序。操作期间请勿关闭应用。',
      ...(undo ? [
        '仅在没有 J4 业务记录时允许回退。回退保留升级后新增的会议，不恢复已删除的内容。',
        '此操作仅处理数据库，不安装旧版。完成后应用会退出。',
      ] : [
        '首次升级时会校验内存中的一致性备份，再通过事务将正式会议库从 v8 升至 v9。不会留下可供日后恢复的备份文件。',
        '旧版无法直接打开 v9。仅在没有 J4 业务记录时可通过 --rollback-j4 回退。',
        '可查阅、撤销本人确认和删除本机决定。当前暂停新增确认、修订、重新确认和业务撤回。',
        '下次普通启动将关闭 J4，保留已升级的数据库。',
      ]),
    ].join('\n\n'),
    buttons: undo ? ['取消', '回退到 v8'] : ['本次不启用', '同意并启用'],
    defaultId: 0, cancelId: 0, noLink: true,
  });
  if (answer !== 1) return undo ? 'quit' : undefined;
  const confirmed = checkedPaths();
  if (target.dataDir !== confirmed.dataDir || target.executable !== confirmed.executable) {
    throw Error('Launch changed');
  }
  if (!undo) return confirmed;
  const ok = await rollback(confirmed);
  dialog.showMessageBoxSync({
    type: ok ? 'info' : 'error', title: 'Meeting Copilot · 回退结果',
    message: ok ? '已回退到 v8。' : '未能确认回退成功，请暂时保留当前版本。',
    detail: ok ? '你可以重新启动应用。' : '请确认已停止其他进程、会议库为 v9 且没有 J4 业务记录。请勿手动替换数据库。',
    buttons: ['关闭'],
  });
  return 'quit';
}

export function showReleaseHelp(active: boolean) {
  dialog.showMessageBoxSync({
    type: 'info', title: 'Meeting Copilot · 本机决定',
    message: active ? '本次已选择启用 J4' : '本次未启用 J4',
    detail: '请先从托盘退出应用，再按 Win + R，输入以下命令并核对本机确认框。\n\n' +
      '仅本次启用（首次需要升级正式会议库）\n"' + process.execPath + '" --enable-j4\n\n' +
      '回退到 v8（仅限没有 J4 业务记录时）\n"' + process.execPath + '" --rollback-j4',
    buttons: ['知道了'],
  });
}
