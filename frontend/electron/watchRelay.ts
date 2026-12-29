/**
 * Controlled Electron main-process directed watch relay (M28-FE-004, T35-5).
 *
 * All six `w28:watch-*` IPC channel names live EXCLUSIVELY in this module so
 * ordinary/J4 `main.js` and `preload.js` bundles carry zero relay strings.
 *
 * Security invariants (`LIVE.md §7`):
 * - Verifies `sender === win.webContents`, `senderFrame === win.webContents.mainFrame`,
 *   non-destroyed, exact `file:` `dist/index.html` URL (`?window=floating` ONLY for floating).
 * - Plain-object exact-key schemas, 8 KiB UTF-8 payload cap, random 32-hex `binding`/`link`.
 * - Fixed error codes only (`unavailable` / `stale` / `invalid` / `limit`), zero content logging.
 * - Per-link-per-revision `requestId` dedup + action/target coalescing capped at 64 entries.
 * - Never exposes arbitrary IPC forwarding, utterances, speakers, history IDs, or `includeSelf`.
 */

import { randomBytes } from 'node:crypto';
import type { BrowserWindow, IpcMain, IpcMainInvokeEvent, IpcRenderer } from 'electron';

export const WATCH_IPC_CHANNELS = {
  BIND: 'w28:watch-bind',
  JOIN: 'w28:watch-join',
  PUBLISH: 'w28:watch-publish',
  INTENT: 'w28:watch-intent',
  CLEAR: 'w28:watch-clear',
  EVENT: 'w28:watch-event',
} as const;

export const WATCH_MAX_PAYLOAD_BYTES = 8_192;
export const WATCH_MAX_TOPICS = 6;
export const WATCH_MAX_INTENTS_PER_LINK = 64;

const HEX32_RE = /^[a-f0-9]{32}$/;
const SAFE_ID_RE = /^[^\u0000-\u001F\u007F-\u009F]{1,128}$/;
const VALID_STATES = new Set(['clear', 'review', 'unseen', 'incomplete']);
const VALID_ACTIONS = new Set(['open_topic', 'propose_mark']);

export type WatchRelayErrorCode = 'unavailable' | 'stale' | 'invalid' | 'limit';

export type WatchRelayResult<T = Record<string, never>> =
  | { ok: true; value: T }
  | { ok: false; code: WatchRelayErrorCode };

export interface WatchSnapshotItem {
  topicId: string;
  question: string;
  state: 'clear' | 'review' | 'unseen' | 'incomplete';
}

export interface WatchRelayBridge {
  bind(input: { meetingId: string; watchId: string }): Promise<WatchRelayResult<{ binding: string }>>;
  join(input: { meetingId: string }): Promise<WatchRelayResult<{ link: string }>>;
  publish(input: {
    binding: string;
    link: string;
    revision: number;
    items: WatchSnapshotItem[];
  }): Promise<WatchRelayResult>;
  sendIntent(input: {
    link: string;
    revision: number;
    requestId: string;
    action: 'open_topic' | 'propose_mark';
    target: string;
  }): Promise<WatchRelayResult>;
  clear(input: { binding?: string; link?: string }): Promise<WatchRelayResult>;
  onEvent(callback: (event: Record<string, unknown>) => void): () => void;
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return false;
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

function hasExactKeys(obj: Record<string, unknown>, keys: string[]): boolean {
  const actual = Object.keys(obj);
  if (actual.length !== keys.length) return false;
  return keys.every((k) => Object.prototype.hasOwnProperty.call(obj, k));
}

function withinByteLimit(value: unknown): boolean {
  try {
    return Buffer.byteLength(JSON.stringify(value), 'utf8') <= WATCH_MAX_PAYLOAD_BYTES;
  } catch {
    return false;
  }
}

function randomHex16(): string {
  return randomBytes(16).toString('hex');
}

function fail(code: WatchRelayErrorCode): WatchRelayResult<never> {
  return { ok: false, code };
}

export interface RelayWindowLike {
  isDestroyed(): boolean;
  isVisible(): boolean;
  webContents: {
    getURL(): string;
    mainFrame: { url: string };
    send(channel: string, payload: unknown): void;
    on?(event: string, listener: (...args: unknown[]) => void): void;
  };
  on?(event: string, listener: (...args: unknown[]) => void): void;
  once?(event: string, listener: (...args: unknown[]) => void): void;
}

export interface RelayEventLike {
  sender: unknown;
  senderFrame: { url: string } | null;
}

interface BindingState {
  binding: string;
  meetingId: string;
  watchId: string;
  mainGen: number;
}

interface LinkState {
  link: string;
  binding: string;
  meetingId: string;
  revision: number;
  floatGen: number;
  seenRequests: Set<string>;
  seenActions: Set<string>;
}

export class WatchRelayHost {
  private readonly getMainWindow: () => RelayWindowLike | null;
  private readonly getFloatingWindow: () => RelayWindowLike | null;
  private readonly mainUrl: string;
  private readonly floatingUrl: string;
  private mainGen = 0;
  private floatGen = 0;
  private activeBinding: BindingState | null = null;
  private activeLink: LinkState | null = null;

  constructor(options: {
    getMainWindow: () => RelayWindowLike | null;
    getFloatingWindow: () => RelayWindowLike | null;
    distIndexUrl: string;
  }) {
    this.getMainWindow = options.getMainWindow;
    this.getFloatingWindow = options.getFloatingWindow;
    this.mainUrl = options.distIndexUrl;
    this.floatingUrl = `${options.distIndexUrl}?window=floating`;
  }

  private acceptsWindow(
    event: RelayEventLike,
    win: RelayWindowLike | null,
    expectedUrl: string,
    requireVisible: boolean,
  ): win is RelayWindowLike {
    if (!win || win.isDestroyed()) return false;
    if (requireVisible && !win.isVisible()) return false;
    if (event.sender !== win.webContents) return false;
    if (!event.senderFrame || event.senderFrame !== win.webContents.mainFrame) return false;
    if (event.senderFrame.url !== expectedUrl) return false;
    if (win.webContents.getURL() !== expectedUrl) return false;
    return true;
  }

  private sendTo(win: RelayWindowLike | null, expectedUrl: string, payload: Record<string, unknown>): void {
    if (!win || win.isDestroyed()) return;
    if (win.webContents.getURL() !== expectedUrl) return;
    try {
      win.webContents.send(WATCH_IPC_CHANNELS.EVENT, payload);
    } catch {
      // Never propagate IPC errors into window lifecycle.
    }
  }

  invalidateMain(): void {
    this.mainGen += 1;
    const oldLink = this.activeLink;
    this.activeBinding = null;
    this.activeLink = null;
    if (oldLink) {
      this.sendTo(this.getFloatingWindow(), this.floatingUrl, {
        type: 'cleared',
        link: oldLink.link,
      });
    }
  }

  invalidateFloating(): void {
    this.floatGen += 1;
    const oldLink = this.activeLink;
    const oldBinding = this.activeBinding;
    this.activeLink = null;
    if (oldLink) {
      this.sendTo(this.getFloatingWindow(), this.floatingUrl, {
        type: 'cleared',
        link: oldLink.link,
      });
    }
    if (oldLink && oldBinding) {
      this.sendTo(this.getMainWindow(), this.mainUrl, {
        type: 'detached',
        binding: oldBinding.binding,
        link: oldLink.link,
      });
    }
  }

  bind(event: RelayEventLike, input: unknown): WatchRelayResult<{ binding: string }> {
    const mainWin = this.getMainWindow();
    if (!this.acceptsWindow(event, mainWin, this.mainUrl, false)) return fail('invalid');
    if (!withinByteLimit(input) || !isPlainObject(input) || !hasExactKeys(input, ['meetingId', 'watchId'])) {
      return fail('invalid');
    }
    const { meetingId, watchId } = input;
    if (
      typeof meetingId !== 'string' || !SAFE_ID_RE.test(meetingId) ||
      typeof watchId !== 'string' || !HEX32_RE.test(watchId)
    ) {
      return fail('invalid');
    }

    // Revoke any previous binding & link before issuing a new binding.
    this.invalidateMain();
    const binding = randomHex16();
    this.activeBinding = {
      binding,
      meetingId,
      watchId,
      mainGen: this.mainGen,
    };
    return { ok: true, value: { binding } };
  }

  join(event: RelayEventLike, input: unknown): WatchRelayResult<{ link: string }> {
    const floatWin = this.getFloatingWindow();
    if (!this.acceptsWindow(event, floatWin, this.floatingUrl, true)) return fail('invalid');
    if (!withinByteLimit(input) || !isPlainObject(input) || !hasExactKeys(input, ['meetingId'])) {
      return fail('invalid');
    }
    const { meetingId } = input;
    if (typeof meetingId !== 'string' || !SAFE_ID_RE.test(meetingId)) return fail('invalid');
    if (!this.activeBinding || this.activeBinding.meetingId !== meetingId) {
      return fail('unavailable');
    }

    // Replace previous link cleanly.
    if (this.activeLink) {
      this.invalidateFloating();
    }
    const link = randomHex16();
    this.activeLink = {
      link,
      binding: this.activeBinding.binding,
      meetingId,
      revision: 0,
      floatGen: this.floatGen,
      seenRequests: new Set(),
      seenActions: new Set(),
    };
    const mainWin = this.getMainWindow();
    this.sendTo(mainWin, this.mainUrl, {
      type: 'ready',
      binding: this.activeBinding.binding,
      link,
    });
    return { ok: true, value: { link } };
  }

  publish(event: RelayEventLike, input: unknown): WatchRelayResult {
    const mainWin = this.getMainWindow();
    if (!this.acceptsWindow(event, mainWin, this.mainUrl, false)) return fail('invalid');
    if (!withinByteLimit(input) || !isPlainObject(input) || !hasExactKeys(input, ['binding', 'link', 'revision', 'items'])) {
      return fail('invalid');
    }
    const { binding, link, revision, items } = input;
    if (
      typeof binding !== 'string' || !HEX32_RE.test(binding) ||
      typeof link !== 'string' || !HEX32_RE.test(link) ||
      typeof revision !== 'number' || !Number.isSafeInteger(revision) || revision < 1 ||
      !Array.isArray(items) || items.length > WATCH_MAX_TOPICS
    ) {
      return fail('invalid');
    }
    if (
      !this.activeBinding ||
      !this.activeLink ||
      this.activeBinding.binding !== binding ||
      this.activeLink.link !== link ||
      this.activeBinding.mainGen !== this.mainGen ||
      this.activeLink.floatGen !== this.floatGen
    ) {
      return fail('stale');
    }
    if (revision <= this.activeLink.revision) {
      return fail('stale');
    }

    const sanitized: WatchSnapshotItem[] = [];
    for (const rawItem of items) {
      if (!isPlainObject(rawItem) || !hasExactKeys(rawItem, ['topicId', 'question', 'state'])) {
        return fail('invalid');
      }
      const { topicId, question, state } = rawItem;
      if (
        typeof topicId !== 'string' || !HEX32_RE.test(topicId) ||
        typeof question !== 'string' || question.trim().length === 0 || question.length > 160 ||
        typeof state !== 'string' || !VALID_STATES.has(state)
      ) {
        return fail('invalid');
      }
      sanitized.push({
        topicId,
        question,
        state: state as WatchSnapshotItem['state'],
      });
    }

    const floatWin = this.getFloatingWindow();
    if (!floatWin || floatWin.isDestroyed() || !floatWin.isVisible()) {
      return fail('unavailable');
    }
    this.activeLink.revision = revision;
    this.sendTo(floatWin, this.floatingUrl, {
      type: 'snapshot',
      link,
      revision,
      items: sanitized,
    });
    return { ok: true, value: {} };
  }

  sendIntent(event: RelayEventLike, input: unknown): WatchRelayResult {
    const floatWin = this.getFloatingWindow();
    if (!this.acceptsWindow(event, floatWin, this.floatingUrl, true)) return fail('invalid');
    if (
      !withinByteLimit(input) ||
      !isPlainObject(input) ||
      !hasExactKeys(input, ['link', 'revision', 'requestId', 'action', 'target'])
    ) {
      return fail('invalid');
    }
    const { link, revision, requestId, action, target } = input;
    if (
      typeof link !== 'string' || !HEX32_RE.test(link) ||
      typeof revision !== 'number' || !Number.isSafeInteger(revision) || revision < 1 ||
      typeof requestId !== 'string' || !HEX32_RE.test(requestId) ||
      typeof action !== 'string' || !VALID_ACTIONS.has(action) ||
      typeof target !== 'string' || !SAFE_ID_RE.test(target)
    ) {
      return fail('invalid');
    }
    if (action === 'open_topic' && !HEX32_RE.test(target)) {
      return fail('invalid');
    }
    if (
      !this.activeBinding ||
      !this.activeLink ||
      this.activeLink.link !== link ||
      this.activeLink.binding !== this.activeBinding.binding ||
      this.activeLink.floatGen !== this.floatGen ||
      this.activeBinding.mainGen !== this.mainGen
    ) {
      return fail('stale');
    }
    if (revision !== this.activeLink.revision) {
      return fail('stale');
    }
    const reqKey = `${revision}:${requestId}`;
    const actKey = `${revision}:${action}:${target}`;
    if (this.activeLink.seenRequests.has(reqKey) || this.activeLink.seenActions.has(actKey)) {
      return { ok: true, value: {} };
    }
    if (this.activeLink.seenRequests.size >= WATCH_MAX_INTENTS_PER_LINK) {
      return fail('limit');
    }
    this.activeLink.seenRequests.add(reqKey);
    this.activeLink.seenActions.add(actKey);

    this.sendTo(this.getMainWindow(), this.mainUrl, {
      type: 'intent',
      binding: this.activeBinding.binding,
      link,
      revision,
      requestId,
      action,
      target,
    });
    return { ok: true, value: {} };
  }

  clear(event: RelayEventLike, input: unknown): WatchRelayResult {
    if (!withinByteLimit(input) || !isPlainObject(input)) return fail('invalid');
    const keys = Object.keys(input);
    if (keys.length !== 1) return fail('invalid');

    if (keys[0] === 'binding') {
      const mainWin = this.getMainWindow();
      if (!this.acceptsWindow(event, mainWin, this.mainUrl, false)) return fail('invalid');
      const binding = input.binding;
      if (typeof binding !== 'string' || !HEX32_RE.test(binding)) return fail('invalid');
      if (this.activeBinding && this.activeBinding.binding === binding) {
        this.invalidateMain();
      }
      return { ok: true, value: {} };
    }

    if (keys[0] === 'link') {
      const floatWin = this.getFloatingWindow();
      if (!this.acceptsWindow(event, floatWin, this.floatingUrl, false)) return fail('invalid');
      const link = input.link;
      if (typeof link !== 'string' || !HEX32_RE.test(link)) return fail('invalid');
      if (this.activeLink && this.activeLink.link === link) {
        this.invalidateFloating();
      }
      return { ok: true, value: {} };
    }

    return fail('invalid');
  }
}

export function registerWatchRelay(options: {
  ipcMain: IpcMain;
  getMainWindow: () => BrowserWindow | null;
  getFloatingWindow: () => BrowserWindow | null;
  distIndexUrl: string;
}): WatchRelayHost {
  const host = new WatchRelayHost({
    getMainWindow: options.getMainWindow,
    getFloatingWindow: options.getFloatingWindow,
    distIndexUrl: options.distIndexUrl,
  });

  const { ipcMain } = options;
  ipcMain.handle(WATCH_IPC_CHANNELS.BIND, (e: IpcMainInvokeEvent, input: unknown) =>
    host.bind(e, input),
  );
  ipcMain.handle(WATCH_IPC_CHANNELS.JOIN, (e: IpcMainInvokeEvent, input: unknown) =>
    host.join(e, input),
  );
  ipcMain.handle(WATCH_IPC_CHANNELS.PUBLISH, (e: IpcMainInvokeEvent, input: unknown) =>
    host.publish(e, input),
  );
  ipcMain.handle(WATCH_IPC_CHANNELS.INTENT, (e: IpcMainInvokeEvent, input: unknown) =>
    host.sendIntent(e, input),
  );
  ipcMain.handle(WATCH_IPC_CHANNELS.CLEAR, (e: IpcMainInvokeEvent, input: unknown) =>
    host.clear(e, input),
  );
  return host;
}

export function createWatchRelayPreloadBridge(ipcRenderer: IpcRenderer): WatchRelayBridge {
  return {
    bind: (input) => ipcRenderer.invoke(WATCH_IPC_CHANNELS.BIND, input),
    join: (input) => ipcRenderer.invoke(WATCH_IPC_CHANNELS.JOIN, input),
    publish: (input) => ipcRenderer.invoke(WATCH_IPC_CHANNELS.PUBLISH, input),
    sendIntent: (input) => ipcRenderer.invoke(WATCH_IPC_CHANNELS.INTENT, input),
    clear: (input) => ipcRenderer.invoke(WATCH_IPC_CHANNELS.CLEAR, input),
    onEvent: (callback) => {
      const listener = (_event: unknown, payload: Record<string, unknown>) => {
        callback(payload);
      };
      ipcRenderer.on(WATCH_IPC_CHANNELS.EVENT, listener);
      return () => {
        ipcRenderer.removeListener(WATCH_IPC_CHANNELS.EVENT, listener);
      };
    },
  };
}
