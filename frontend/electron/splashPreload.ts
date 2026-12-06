import { ipcRenderer, type IpcRendererEvent } from 'electron';
import type { SplashActionName, SplashStatePayload } from './types';

/**
 * Sandboxed preload strictly for the frameless startup splash screen (`splash.html`).
 * Keeps `splash.html` completely script-free (`script-src 'none'`) while allowing
 * main.ts to push live startup stage rows, progress, version, theme, slow-boot elapsed
 * seconds, error recovery details, and fade-out state.
 * Zero relative runtime imports (`sandbox: true` safe).
 */
const SPLASH_STATE_CHANNEL = 'copilot:splash-state';
const SPLASH_ACTION_CHANNEL = 'copilot:splash-action';

let pendingPayload: SplashStatePayload | null = null;

function formatRightMetric(payload: SplashStatePayload): string {
  if (payload.mode === 'error') {
    return '启动异常';
  }
  if (payload.mode === 'slow' && typeof payload.elapsedSeconds === 'number') {
    return `${Math.max(1, Math.floor(payload.elapsedSeconds))}s`;
  }
  if (typeof payload.progress === 'number' && Number.isFinite(payload.progress)) {
    const clamped = Math.max(0, Math.min(100, Math.round(payload.progress)));
    return `${clamped}%`;
  }
  return '';
}

function applySplashState(payload: SplashStatePayload): void {
  const card = document.getElementById('splash-card');
  const statusEl = document.getElementById('splash-status');
  const fillEl = document.getElementById('splash-bar-fill');
  const trackEl = document.getElementById('splash-bar-track');
  const versionEl = document.getElementById('splash-version');
  const metricEl = document.getElementById('splash-metric');
  const errTitleEl = document.getElementById('splash-error-title');
  const errDetailEl = document.getElementById('splash-error-detail');

  if (card) {
    if (payload.theme === 'dark' || payload.theme === 'light') {
      document.documentElement.dataset.theme = payload.theme;
      card.dataset.theme = payload.theme;
    }
    card.dataset.mode = payload.mode ?? 'normal';
    if (payload.exiting) {
      card.dataset.exiting = 'true';
    } else {
      delete card.dataset.exiting;
    }
  }

  if (statusEl && typeof payload.status === 'string') {
    statusEl.textContent = payload.status;
  }

  if (fillEl && typeof payload.progress === 'number' && Number.isFinite(payload.progress)) {
    const clamped = Math.max(0, Math.min(100, Math.round(payload.progress)));
    fillEl.style.width = `${clamped}%`;
    if (trackEl) {
      trackEl.setAttribute('aria-valuenow', String(clamped));
    }
  }

  if (metricEl) {
    const rightMetric = formatRightMetric(payload);
    if (rightMetric) {
      metricEl.textContent = rightMetric;
    }
  }

  if (versionEl && typeof payload.version === 'string' && payload.version.trim()) {
    versionEl.textContent = payload.version.startsWith('v')
      ? payload.version
      : `v${payload.version}`;
  }

  if (Array.isArray(payload.stages)) {
    for (let i = 0; i < 4; i++) {
      const stage = payload.stages[i];
      const row = document.getElementById(`splash-stage-${i}`);
      const labelEl = document.getElementById(`splash-stage-label-${i}`);
      const metaEl = document.getElementById(`splash-stage-meta-${i}`);
      if (!stage || !row) {
        continue;
      }
      row.dataset.state = stage.state;
      if (labelEl) {
        labelEl.textContent = stage.label;
      }
      if (metaEl) {
        metaEl.textContent = stage.meta;
      }
    }
  }

  if (errTitleEl && typeof payload.errorTitle === 'string' && payload.errorTitle.trim()) {
    errTitleEl.textContent = payload.errorTitle;
  }

  if (errDetailEl && typeof payload.errorDetail === 'string' && payload.errorDetail.trim()) {
    errDetailEl.textContent = payload.errorDetail;
  }
}

function wireRecoveryActions(): void {
  const bindings: Array<[string, SplashActionName]> = [
    ['splash-retry-btn', 'retry'],
    ['splash-logs-btn', 'open-logs'],
    ['splash-enter-btn', 'enter-anyway'],
  ];
  for (const [id, action] of bindings) {
    const btn = document.getElementById(id);
    if (!btn) {
      continue;
    }
    btn.addEventListener('click', () => {
      ipcRenderer.send(SPLASH_ACTION_CHANNEL, action);
    });
  }
}

ipcRenderer.on(SPLASH_STATE_CHANNEL, (_event: IpcRendererEvent, payload: SplashStatePayload) => {
  if (!payload || typeof payload !== 'object') {
    return;
  }
  pendingPayload = { ...(pendingPayload ?? {}), ...payload };
  if (document.readyState === 'loading') {
    return;
  }
  applySplashState(pendingPayload);
});

window.addEventListener('DOMContentLoaded', () => {
  wireRecoveryActions();
  if (pendingPayload) {
    applySplashState(pendingPayload);
  }
});
