/**
 * Isolated opt-in Wave 28 watch relay preload script (M5 / W28-10-06).
 *
 * Built ONLY when `W28_WATCH_RELAY_BUILD=true` via `frontend/desktop.build.mjs`.
 * Ordinary and J4 builds MUST never ship this file or expose `w28WatchRelay`.
 */

import { contextBridge, ipcRenderer } from 'electron';
import { createWatchRelayPreloadBridge } from './watchRelay';

contextBridge.exposeInMainWorld('w28WatchRelay', createWatchRelayPreloadBridge(ipcRenderer));
