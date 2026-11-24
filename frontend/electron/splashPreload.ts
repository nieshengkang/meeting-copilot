import { ipcRenderer, type IpcRendererEvent } from 'electron';
import type { SplashStatePayload } from './types';

/**
 * Sandboxed preload strictly for the frameless startup splash screen (`splash.html`).
 * Keeps `splash.html` completely script-free (`script-src 'none'`) while allowing
 * main.ts to push live startup stage text, progress, version, theme, and fade-out state.
 * Zero relative runtime imports (`sandbox: true` safe).
 */
const SPLASH_STATE_CHANNEL = 'copilot:splash-state';

let pendingPayload: SplashStatePayload | null = null;

function applySplashState(payload: SplashStatePayload): void {
  const card = document.getElementById('splash-card');
  const statusEl = document.getElementById('splash-status');
  const fillEl = document.getElementById('splash-bar-fill');
  const versionEl = document.getElementById('splash-version');

  if (card) {
    if (payload.theme === 'dark' || payload.theme === 'light') {
      document.documentElement.dataset.theme = payload.theme;
      card.dataset.theme = payload.theme;
    }
    if (payload.exiting) {
      card.dataset.exiting = 'true';
    }
  }

  if (statusEl && typeof payload.status === 'string') {
    statusEl.textContent = payload.status;
  }

  if (fillEl && typeof payload.progress === 'number' && Number.isFinite(payload.progress)) {
    const clamped = Math.max(0, Math.min(100, Math.round(payload.progress)));
    fillEl.style.width = `${clamped}%`;
  }

  if (versionEl && typeof payload.version === 'string' && payload.version.trim()) {
    versionEl.textContent = payload.version.startsWith('v')
      ? payload.version
      : `v${payload.version}`;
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
  if (pendingPayload) {
    applySplashState(pendingPayload);
  }
});
