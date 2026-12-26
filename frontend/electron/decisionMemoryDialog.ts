import { app, BrowserWindow, dialog, ipcMain, type IpcMainEvent } from 'electron';
import path from 'node:path';
import type { CleanupRow, Preview, TrustedDialogs } from './decisionMemoryHost';
import type { Panel } from './decisionMemoryDialogPreload';
import { actions, states, type Labels } from './decisionMemoryTypes';

function triple(labels: Labels) {
  const values = [labels.object_label, labels.metric, labels.scope];
  if (!values.every(v => typeof v === 'string' && v.trim())) throw Error();
  return '对象　' + values[0] + '\n指标　' + values[1] + '\n适用范围　' + values[2];
}
function summary(r: CleanupRow) {
  return triple(r.labels) + '\n' + states[r.state] + '　确认于 ' + r.confirmed_at + '　更新于 ' + r.state_at;
}
export function panelFor(data: Preview | (CleanupRow & { impact: string })): Panel {
  const title = 'action' in data ? actions[data.action] : actions.forget;
  const panel: Panel = { title, lines: [], choices: ['继续核对并' + title] };
  const line = (text: string) => panel.lines.push({ text });
  if ('action' in data) {
    line(triple(data.labels));
    if (data.action !== 'confirm') {
      if (!data.target || !data.previous) throw Error();
      line('原记录　' + data.target.decision_id + ' · 第 ' + data.target.revision + ' 版 · ' + states[data.target.state]);
    }
    if (!data.source && data.action !== 'revoke' && data.action !== 'forget') throw Error();
    for (const [name, e] of [['前版', data.previous], ['本次', data.source]] as const) {
      if (!e) continue;
      line(name + '　' + e.meeting_id + ' / ' + e.utterance_id + ' · ' + e.start_ms + ' 毫秒');
      if (!e.valid) {
        if (e === data.source) throw Error();
        line('原证据失效，不提供变更后的内容。');
        continue;
      }
      if (!e.text || !e.started_at || !e.speaker_name || !Number.isInteger(e.start_cp) ||
        !Number.isInteger(e.end_cp) || e.start_cp < 0 || e.end_cp <= e.start_cp ||
        e.end_cp > [...e.text].length || [...e.text].length > 600) throw Error();
      line((e.title || '未命名会议') + ' · ' + e.started_at + ' · ' + e.speaker_name);
      panel.lines.push({ text: e.text, range: [e.start_cp, e.end_cp] });
    }
    line('请核对高亮表述能否独立证明本次操作，对象、指标和适用范围是否一致。个人确认不代表正式审批。');
    line('仅保存在本机，直至本人删除或来源级联清除。不会自动导出，原工具仍可读原会议。回执保留 24 小时。');
  } else line(summary(data));
  if (typeof data.impact !== 'string' || !data.impact.trim()) throw Error();
  line(data.impact);
  if (title === actions.forget) line('将永久删除整条记忆的全部版本和回执，保留会议原文。');
  return panel;
}

export class DecisionDialogs implements TrustedDialogs {
  private modal?: BrowserWindow;
  private native?: AbortController;
  constructor(private parent: BrowserWindow) {}

  close() {
    this.native?.abort();
    if (this.modal && !this.modal.isDestroyed()) this.modal.destroy();
  }

  private async confirm(message: string, accept: string, deadline = Infinity) {
    // A Win32 dialog can take focus from its owner. WM_ACTIVATEAPP separately
    // records deactivation even if the user returns before the promise resolves.
    const activation = 0x001c;
    const owner = this.parent;
    if (process.platform !== 'win32' || !owner.isFocused() || owner.isWindowMessageHooked(activation) ||
      this.native || performance.now() >= deadline) return false;
    const gate = this.native = new AbortController();
    const deactivate = () => gate.abort();
    const otherWindow = (_: unknown, win: BrowserWindow) => { if (win !== owner) deactivate(); };
    const timer = Number.isFinite(deadline) ? setTimeout(deactivate, deadline - performance.now()) : undefined;
    try {
      owner.hookWindowMessage(activation, active => {
        if (!active.length || !active[0]) deactivate();
      });
      owner.once('hide', deactivate);
      owner.once('closed', deactivate);
      app.on('browser-window-focus', otherWindow);
      const { response } = await dialog.showMessageBox(owner, {
        type: 'warning', message, buttons: ['取消', accept], defaultId: 0, cancelId: 0,
        noLink: true, signal: gate.signal,
      });
      return !gate.signal.aborted && response === 1 && !owner.isDestroyed() && owner.isFocused() &&
        performance.now() < deadline;
    } finally {
      clearTimeout(timer);
      app.removeListener('browser-window-focus', otherWindow);
      owner.removeListener('hide', deactivate);
      owner.removeListener('closed', deactivate);
      if (!owner.isDestroyed()) owner.unhookWindowMessage(activation);
      this.native = undefined;
    }
  }

  authorize() {
    return this.confirm('将跨会议列出本人确认的标签、状态和时间，仅供删除。', '打开本机清理页');
  }

  async choose(rows: CleanupRow[], more: boolean, deadline: number) {
    const choice = await this.show({
      title: '本机清理 · 逐条删除',
      lines: [{ text: rows.length ? '仅选择能确定的一项。标签相同无法辨认时，请取消。' : '没有可清除的记录。' }],
      choices: [...rows.map(summary), ...(more ? ['下一页'] : [])],
    }, deadline);
    return choice < 0 ? 'cancel' as const : choice === rows.length ? 'next' as const : choice;
  }

  async review(data: Preview | (CleanupRow & { impact: string }), deadline: number) {
    const panel = panelFor(data);
    if (await this.show(panel, deadline) !== 0 || performance.now() >= deadline) return false;
    return this.confirm('已逐项核对，确定要' + panel.title + '？', panel.title, deadline);
  }

  private show(panel: Panel, deadline: number): Promise<number> {
    if (!this.parent.isFocused() || this.modal || deadline <= performance.now()) return Promise.resolve(-1);
    return new Promise(resolve => {
      const win = this.modal = new BrowserWindow({
        parent: this.parent, modal: true, show: false, width: 710, height: 730,
        autoHideMenuBar: true, minimizable: false, fullscreenable: false,
        webPreferences: {
          sandbox: true, contextIsolation: true, nodeIntegration: false, devTools: false,
          partition: 'j4-panel', preload: path.join(__dirname, 'decisionMemoryDialogPreload.js'),
        },
      });
      const contents = win.webContents;
      let answer = -1;
      const cancel = () => { if (!win.isDestroyed()) win.close(); };
      const timer = setTimeout(cancel, deadline - performance.now());
      const onAnswer = (event: IpcMainEvent, index: number) => {
        if (event.sender !== contents || event.senderFrame !== contents.mainFrame) return;
        if (win.isFocused() && Number.isInteger(index) && index >= 0 && index < panel.choices.length &&
          performance.now() < deadline) answer = index;
        win.removeListener('blur', cancel);
        if (win.isFocused() && !this.parent.isDestroyed()) {
          this.parent.setEnabled(true);
          this.parent.show();
          this.parent.focus();
        }
        win.hide();
        win.destroy();
      };
      win.once('closed', () => {
        clearTimeout(timer);
        ipcMain.removeListener('j4:panel', onAnswer);
        this.modal = undefined;
        setTimeout(() => resolve(answer), 50);
      });
      ipcMain.on('j4:panel', onAnswer);
      win.setMenu(null);
      win.setContentProtection(true);
      win.once('blur', cancel);
      contents.setWindowOpenHandler(() => ({ action: 'deny' }));
      contents.on('will-navigate', event => { event.preventDefault(); cancel(); });
      contents.once('render-process-gone', cancel);
      void win.loadFile(path.join(__dirname, 'decisionMemoryDialog.html')).then(() => {
        if (win.isDestroyed() || !this.parent.isFocused()) return cancel();
        win.show();
        contents.send('j4:panel', panel);
      }).catch(cancel);
    });
  }
}
