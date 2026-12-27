// @vitest-environment node
// In-memory window events only. No real Electron process or database.
import { EventEmitter } from 'node:events';
import type { BrowserWindow } from 'electron';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { DecisionDialogs } from '../electron/decisionMemoryDialog';
import type { Preview } from '../electron/decisionMemoryHost';

const native = vi.hoisted(() => vi.fn(() => 1));
vi.mock('electron', () => ({
  get app() { return app; },
  get ipcMain() { return ipc; },
  get BrowserWindow() { return WindowStub; },
  dialog: { showMessageBoxSync: native },
}));

const app = new EventEmitter();
const ipc = new EventEmitter();
let focused: WindowStub;
let owner: WindowStub;
let panel: WindowStub;
let dialogs: DecisionDialogs;

class WindowStub extends EventEmitter {
  webContents = Object.assign(new EventEmitter(), { mainFrame: {}, send: vi.fn(), setWindowOpenHandler: vi.fn() });
  activation?: (active: Buffer) => void;
  destroyed = false;
  constructor() { super(); panel = this; }
  isWindowMessageHooked() { return !!this.activation; }
  hookWindowMessage(id: number, hook: (active: Buffer) => void) {
    expect(id).toBe(0x001c);
    this.activation = hook;
  }
  unhookWindowMessage() { this.activation = undefined; }
  isDestroyed() { return this.destroyed; }
  isFocused() { return focused === this; }
  focus() { focused = this; app.emit('browser-window-focus', {}, this); }
  show() { this.focus(); }
  hide() { this.emit('hide'); }
  destroy() { this.destroyed = true; this.emit('closed'); }
  close() { this.destroy(); }
  loadFile() { return Promise.resolve(); }
  setMenu() {}
  setEnabled() {}
  setContentProtection() {}
}

const preview: Preview = {
  action: 'confirm', target: null, previous: null, impact: '本机记录',
  labels: { object_label: '退款', metric: '上限', scope: '首单' },
  source: {
    meeting_id: 'a', utterance_id: 'u', start_cp: 0, end_cp: 9, valid: true,
    speaker_name: '甲', text: '决定退款上限为百元。', start_ms: 5, started_at: '2026-01-01T00:00:00Z', title: '合成会议',
  },
};

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setImmediate', 'performance'] });
  vi.stubGlobal('process', Object.create(process, { platform: { value: 'win32' } }));
  owner = new WindowStub();
  owner.focus();
  dialogs = new DecisionDialogs(owner as unknown as BrowserWindow);
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  expect(owner.activation).toBeUndefined();
  expect(app.listenerCount('browser-window-focus')).toBe(0);
  expect(ipc.listenerCount('j4:panel')).toBe(0);
  expect(owner.listenerCount('hide') + owner.listenerCount('closed')).toBe(0);
});

async function acceptPanel() {
  await vi.advanceTimersByTimeAsync(0);
  expect(panel.isFocused()).toBe(true);
  const sender = panel.webContents;
  ipc.emit('j4:panel', { sender, senderFrame: sender.mainFrame }, 0);
  expect(panel.destroyed).toBe(true);
  expect(native).not.toHaveBeenCalled();
}

function switchBack() {
  owner.activation?.(Buffer.from([0]));
  owner.activation?.(Buffer.from([1]));
}

it('allows the owned panel and native confirmation in one continuous focused session', async () => {
  const result = dialogs.review(preview, performance.now() + 1000);
  await acceptPanel();
  await vi.advanceTimersByTimeAsync(60);
  expect(await result).toBe(true);
  expect(native).toHaveBeenCalledWith(owner, expect.objectContaining({ defaultId: 0, cancelId: 0 }));
});

it.each(['cancel', 'other window', 'other app', 'hidden', 'expired'])(
  'rejects %s during the panel-to-native handoff before prompting again', async event => {
    const result = dialogs.review(preview, performance.now() + (event === 'expired' ? 20 : 1000));
    await acceptPanel();
    await vi.advanceTimersByTimeAsync(1);
    if (event === 'cancel') dialogs.close();
    if (event === 'other app') switchBack();
    if (event === 'other window') app.emit('browser-window-focus', {}, {});
    if (event === 'hidden') owner.hide();
    owner.focus();
    await vi.advanceTimersByTimeAsync(60);
    expect(await result).toBe(false);
    expect(native).not.toHaveBeenCalled();
  },
);

it('rejects focus loss even when the user returns and accepts the native prompt', async () => {
  native.mockImplementationOnce(() => { switchBack(); return 1; });
  const result = dialogs.review(preview, performance.now() + 1000);
  await acceptPanel();
  await vi.advanceTimersByTimeAsync(60);
  expect(native).toHaveBeenCalledTimes(1);
  expect(await result).toBe(false);
});

it('invalidates a cleanup selection when the host closes during handoff', async () => {
  const result = dialogs.choose([], true, performance.now() + 1000);
  await acceptPanel();
  dialogs.close();
  await vi.advanceTimersByTimeAsync(60);
  expect(await result).toBe('cancel');
});
