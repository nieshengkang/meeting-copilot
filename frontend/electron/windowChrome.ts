import type {
  ResolvedWindowTheme,
  SplashStageItem,
  SplashStatePayload,
} from './types';

/**
 * Matches the 52px TopStatusBar minus its 1px bottom hairline border so
 * Windows 10/11 native caption controls align flush without clipping border-b.
 */
export const TITLE_BAR_OVERLAY_HEIGHT = 51;

/**
 * Threshold (ms) after which a still-starting local engine switches the splash
 * into an honest warm-up notice with live elapsed seconds (OD-027 Anti-Fake).
 */
export const SPLASH_SLOW_BOOT_THRESHOLD_MS = 4000;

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
 * Resolves the initial splash & main-window theme (OD-025):
 * - First launch (no persisted preference): follows Windows system theme;
 * - Subsequent launches: restores the user's last resolved theme to avoid
 *   dark-splash -> light-window (or light -> dark) flashes.
 */
export function resolveInitialWindowTheme(
  savedTheme: unknown,
  systemPrefersDark: boolean,
): ResolvedWindowTheme {
  if (savedTheme === 'dark' || savedTheme === 'light') {
    return savedTheme;
  }
  return systemPrefersDark ? 'dark' : 'light';
}

const SPLASH_STAGE_TEMPLATES = [
  { id: 'workspace', label: '初始化桌面工作区与本地窗口' },
  { id: 'engine', label: '启动本地语音与检索推理引擎' },
  { id: 'secrets', label: '同步 Windows DPAPI 加密配置与知识库索引' },
  { id: 'ready', label: '就绪校验并进入工作区' },
] as const;

/**
 * Builds the real 4-stage Electron startup stepper (Figma Screen N).
 * Maps strictly 1:1 to real Electron main-process lifecycle milestones.
 */
export function buildSplashStages(
  activeIndex: 0 | 1 | 2 | 3 | 4,
  options: { slowElapsedSec?: number; failedAtIndex?: number } = {},
): SplashStageItem[] {
  const { slowElapsedSec, failedAtIndex } = options;
  return SPLASH_STAGE_TEMPLATES.map((tpl, idx) => {
    if (typeof failedAtIndex === 'number' && idx === failedAtIndex) {
      return {
        id: tpl.id,
        label: tpl.label,
        meta: '启动异常',
        state: 'error',
      };
    }
    if (idx < activeIndex) {
      return {
        id: tpl.id,
        label: idx === 3 && activeIndex >= 4 ? '全部就绪 · 正在平滑进入工作区' : tpl.label,
        meta: idx === 3 && activeIndex >= 4 ? '就绪' : '已完成',
        state: 'done',
      };
    }
    if (idx === activeIndex) {
      const isSlowEngine = idx === 1 && typeof slowElapsedSec === 'number' && slowElapsedSec >= 4;
      return {
        id: tpl.id,
        label: isSlowEngine ? `${tpl.label}（首次预热较慢）` : tpl.label,
        meta: isSlowEngine ? `已用 ${Math.floor(slowElapsedSec)}s` : '进行中',
        state: 'active',
      };
    }
    return {
      id: tpl.id,
      label: tpl.label,
      meta: '等待中',
      state: 'pending',
    };
  });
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
 * - Enforces a hard safety cap (`maxWaitMs`) unless paused for interactive error recovery,
 * - Supports explicit error-recovery pause, retry reset, and user-initiated enter-anyway.
 */
export class SplashHandoffCoordinator {
  private readonly minDisplayMs: number;
  private readonly maxWaitMs: number;
  private readonly now: () => number;
  private readonly onHandoff: (reason: 'ready' | 'timeout') => void;

  private shownAt: number | null = null;
  private mainReady = false;
  private backendSettled = false;
  private pausedForError = false;
  private handedOff = false;
  private disposed = false;

  private minDelayTimer: ReturnType<typeof setTimeout> | null = null;
  private rendererTimer: ReturnType<typeof setTimeout> | null = null;
  private maxWaitTimer: ReturnType<typeof setTimeout> | null = null;

  constructor(options: SplashHandoffOptions) {
    this.minDisplayMs = Math.max(0, options.minDisplayMs ?? 1050);
    this.maxWaitMs = Math.max(this.minDisplayMs, options.maxWaitMs ?? 5500);
    this.now = options.now ?? (() => Date.now());
    this.onHandoff = options.onHandoff;

    this.armMaxWaitTimer();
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
    if (this.disposed || this.handedOff || this.pausedForError) {
      return;
    }
    this.backendSettled = true;
    // The extended database validation budget ends when the backend settles.
    if (!this.mainReady && this.rendererTimer === null) {
      this.rendererTimer = setTimeout(() => {
        this.rendererTimer = null;
        if (!this.mainReady && !this.pausedForError) this.triggerHandoff('timeout');
      }, Math.max(this.minDisplayMs, 2500));
    }
    this.evaluate();
  }

  /**
   * Pauses automatic handoff/timeout so the user can inspect the real startup error
   * inside the splash window and choose Retry / Open Logs / Enter Anyway (Screen N4).
   */
  public pauseForErrorRecovery(): void {
    if (this.disposed || this.handedOff) {
      return;
    }
    this.pausedForError = true;
    this.clearTimers();
  }

  /**
   * Resumes waiting after the user clicks "重新启动引擎" in the splash error state.
   */
  public resumeAfterRetry(): void {
    if (this.disposed || this.handedOff) {
      return;
    }
    this.pausedForError = false;
    this.backendSettled = false;
    this.clearTimers();
    this.armMaxWaitTimer();
  }

  /**
   * Immediately reveals the main window when the user clicks "仍进入界面".
   */
  public forceEnterNow(): void {
    if (this.disposed || this.handedOff) {
      return;
    }
    this.pausedForError = false;
    this.triggerHandoff('ready');
  }

  public isPausedForError(): boolean {
    return this.pausedForError;
  }

  public hasHandedOff(): boolean {
    return this.handedOff;
  }

  public dispose(): void {
    this.disposed = true;
    this.clearTimers();
  }

  private armMaxWaitTimer(): void {
    // Unconditional safety net so mainWindow is still revealed even if splash
    // ready-to-show never fires (e.g., headless or GPU-fallback environments).
    this.maxWaitTimer = setTimeout(() => {
      if (!this.pausedForError) {
        this.triggerHandoff('timeout');
      }
    }, this.maxWaitMs);
  }

  private evaluate(): void {
    if (
      this.disposed ||
      this.handedOff ||
      this.pausedForError ||
      !this.mainReady ||
      !this.backendSettled
    ) {
      return;
    }

    const elapsed =
      this.shownAt === null ? this.minDisplayMs : Math.max(0, this.now() - this.shownAt);
    const remaining = this.minDisplayMs - elapsed;
    if (remaining <= 0) {
      this.triggerHandoff('ready');
      return;
    }

    if (this.minDelayTimer === null) {
      this.minDelayTimer = setTimeout(() => {
        this.minDelayTimer = null;
        if (!this.pausedForError) {
          this.triggerHandoff('ready');
        }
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
    if (this.rendererTimer !== null) {
      clearTimeout(this.rendererTimer);
      this.rendererTimer = null;
    }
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
 * its IPC listener) while guaranteeing strictly monotonic progress/status updates
 * (except on explicit user-initiated retry reset).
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
    if (patch.mode) {
      this.state.mode = patch.mode;
    }
    if (typeof patch.elapsedSeconds === 'number' && Number.isFinite(patch.elapsedSeconds)) {
      this.state.elapsedSeconds = Math.max(0, Math.floor(patch.elapsedSeconds));
    }
    if (typeof patch.errorTitle === 'string') {
      this.state.errorTitle = patch.errorTitle;
    }
    if (typeof patch.errorDetail === 'string') {
      this.state.errorDetail = patch.errorDetail;
    }
    if (Array.isArray(patch.stages)) {
      this.state.stages = patch.stages;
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

  /**
   * Resets error/progress state when the user explicitly triggers a splash retry.
   */
  public resetForRetry(patch: SplashStatePayload): SplashStatePayload | null {
    const nextProgress =
      typeof patch.progress === 'number' && Number.isFinite(patch.progress)
        ? Math.max(0, Math.min(100, patch.progress))
        : 56;
    this.lastProgress = nextProgress;
    const preservedTheme = this.state.theme;
    const preservedVersion = this.state.version;
    this.state = {
      ...(preservedTheme ? { theme: preservedTheme } : {}),
      ...(preservedVersion ? { version: preservedVersion } : {}),
      ...patch,
      progress: nextProgress,
      mode: patch.mode ?? 'normal',
      exiting: false,
    };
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
