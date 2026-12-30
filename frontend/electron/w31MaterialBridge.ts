/**
 * Opt-in Wave 31 local read-only material bridge injected ONLY into
 * `dist-electron/w31MaterialPreload.js` by `frontend/desktop.build.mjs` when
 * `W31_LOCAL_FILES_BUILD=true`.
 *
 * Supplies the `materialBridge` global consumed by `frontend/electron/preload.ts` so the
 * main window receives `window.copilotBridge.agentMaterial` without mutating ordinary,
 * J4, W28-only, floating, or splash preloads.
 */

import { ipcRenderer } from 'electron';
import { createAgentMaterialPreloadBridge } from './agentMaterial';

export const materialBridge = createAgentMaterialPreloadBridge(ipcRenderer);
