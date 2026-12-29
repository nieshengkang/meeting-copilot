/**
 * Opt-in Wave 28 watch relay bridge injected ONLY into `dist-electron/w28WatchPreload.js`
 * by `frontend/desktop.build.mjs` when `W28_WATCH_RELAY_BUILD=true`.
 *
 * Supplies the `watchBridge` global consumed by `frontend/electron/preload.ts` so the
 * actual app windows receive `window.copilotBridge.watch` without mutating ordinary or J4 preloads.
 */

import { ipcRenderer } from 'electron';
import { createWatchRelayPreloadBridge } from './watchRelay';

export const watchBridge = createWatchRelayPreloadBridge(ipcRenderer);
