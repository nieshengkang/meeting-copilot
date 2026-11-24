import type { ResolvedWindowTheme, SplashStatePayload } from './types';

/**
 * Matches the 52px TopStatusBar minus its 1px bottom hairline border so
 * Windows 10/11 native caption controls align flush without clipping border-b.
 */
export const TITLE_BAR_OVERLAY_HEIGHT = 51;

export interface TitleBarOverlayAppearance {
  color: string;
  symbolColor: string;
  height: number;
}

export interface WindowThemeChrome {
  backgroundColor: string;
  overlay: TitleBarOverlayAppearance;
}

export function normalizeWindowTheme(value: unknown): ResolvedWindowTheme {
  return value === 'dark' ? 'dark' : 'light';
}

/**
 * Returns transparent Windows titleBarOverlay colors synced with our Feishu-style
 * Light/Dark surface tokens so native minimize/maximize/close icons never clash
 * with TopStatusBar or dimmed modal overlays.
 */
export function getTitleBarThemeConfig(
  theme: ResolvedWindowTheme,
): WindowThemeChrome {
  if (theme === 'dark') {
    return {
      backgroundColor: '#14161A',
      overlay: {
        color: 'rgba(0, 0, 0, 0)',
        symbolColor: '#F3F4F6',
        height: TITLE_BAR_OVERLAY_HEIGHT,
      },
    };
  }
  return {
    backgroundColor: '#F5F6F8',
    overlay: {
      color: 'rgba(0, 0, 0, 0)',
      symbolColor: '#1F2329',
      height: TITLE_BAR_OVERLAY_HEIGHT,
    },
  };
}

export interface SplashHandoffOptions {
  minDisplayMs?: number;
  maxWaitMs?: number;
  now?: () => number;
  onHandoff: (reason: 'ready' | 'timeout') => void;
}

/**
 * Deterministic coordinator for smooth startup splash -> main window handoff:
 * - Waits until BOTH mainWindow (`ready-to-show`) and backend boot settle,
 * - Respects a minimum display window (`minDisplayMs`) so fast boots never flicker,
 * - Enforces a hard safety cap (`maxWaitMs`) so slow/failing backend boots still reveal
 *   the main window (once `mainReady` or after `maxWaitMs`) so the user is never stuck.
 */
export class SplashHandoffCoordinator {
  private readonly minDisplayMs: number;
  private readonly maxWaitMs: number;
  private readonly now: () => number;
  private readonly onHandoff: (reason: 'ready' | 'timeout') => void;

  private shownAt: number | null = null;
  private mainReady = false;
  private backendSettled = false;
  private handedOff = false;
  private disposed = false;

  private minDelayTimer: ReturnType<typeof setTimeout> | null = null;
  private maxWaitTimer: ReturnType<typeof setTimeout> | null = null;

  constructor(options: SplashHandoffOptions) {
    this.minDisplayMs = Math.max(0, options.minDisplayMs ?? 1050);
    this.maxWaitMs = Math.max(this.minDisplayMs, options.maxWaitMs ?? 5500);
    this.now = options.now ?? (() => Date.now());
    this.onHandoff = options.onHandoff;

    // Unconditional safety net so mainWindow is still revealed even if splash
    // ready-to-show never fires (e.g., headless or GPU-fallback environments).
    this.maxWaitTimer = setTimeout(() => {
      this.triggerHandoff('timeout');
    }, this.maxWaitMs);
  }

  public markSplashShown(): void {
    if (this.disposed || this.handedOff || this.shownAt !== null) {
      return;
    }
    this.shownAt = this.now();
    this.evaluate();
  }

  public markMainReady(): void {
    if (this.disposed || this.handedOff) {
      return;
    }
    this.mainReady = true;
    this.evaluate();
  }

  public markBackendSettled(): void {
    if (this.disposed || this.handedOff) {
      return;
    }
    this.backendSettled = true;
    this.evaluate();
  }

  public hasHandedOff(): boolean {
    return this.handedOff;
  }

  public dispose(): void {
    this.disposed = true;
    this.clearTimers();
  }

  private evaluate(): void {
    if (this.disposed || this.handedOff || !this.mainReady || !this.backendSettled) {
      return;
    }

    const elapsed = this.shownAt === null ? this.minDisplayMs : Math.max(0, this.now() - this.shownAt);
    const remaining = this.minDisplayMs - elapsed;
    if (remaining <= 0) {
      this.triggerHandoff('ready');
      return;
    }

    if (this.minDelayTimer === null) {
      this.minDelayTimer = setTimeout(() => {
        this.minDelayTimer = null;
        this.triggerHandoff('ready');
      }, remaining);
    }
  }

  private triggerHandoff(reason: 'ready' | 'timeout'): void {
    if (this.disposed || this.handedOff) {
      return;
    }
    this.handedOff = true;
    this.clearTimers();
    this.onHandoff(reason);
  }

  private clearTimers(): void {
    if (this.minDelayTimer !== null) {
      clearTimeout(this.minDelayTimer);
      this.minDelayTimer = null;
    }
    if (this.maxWaitTimer !== null) {
      clearTimeout(this.maxWaitTimer);
      this.maxWaitTimer = null;
    }
  }
}

/**
 * Buffers splash IPC updates until `dom-ready` (after `splashPreload.js` attaches
 * its IPC listener) while guaranteeing strictly monotonic progress/status updates.
 */
export class SplashStateBuffer {
  private domReady = false;
  private lastProgress = 0;
  private state: SplashStatePayload = {};

  constructor(initialState: SplashStatePayload = {}) {
    this.merge(initialState);
  }

  public merge(patch: SplashStatePayload): SplashStatePayload | null {
    if (patch.theme === 'dark' || patch.theme === 'light') {
      this.state.theme = patch.theme;
    }
    if (typeof patch.version === 'string' && patch.version.trim()) {
      this.state.version = patch.version;
    }
    if (typeof patch.exiting === 'boolean') {
      this.state.exiting = patch.exiting;
    }

    if (typeof patch.progress === 'number' && Number.isFinite(patch.progress)) {
      if (patch.progress >= this.lastProgress) {
        this.lastProgress = patch.progress;
        this.state.progress = patch.progress;
        if (typeof patch.status === 'string') {
          this.state.status = patch.status;
        }
      }
    } else if (typeof patch.status === 'string') {
      this.state.status = patch.status;
    }

    return this.domReady ? { ...this.state } : null;
  }

  public markDomReady(): SplashStatePayload {
    this.domReady = true;
    return { ...this.state };
  }

  public getSnapshot(): SplashStatePayload {
    return { ...this.state };
  }
}
