// Build mode controls what ships. Only the desktop preload grants this window access.
export const memoryBuild = import.meta.env.MODE === 'production' || import.meta.env.MODE === 'j4';
declare const __W28_AGENT_BUILD__: boolean | undefined;
export const reviewBuild = memoryBuild || import.meta.env.MODE === 'review' ||
  (typeof __W28_AGENT_BUILD__ !== 'undefined' && __W28_AGENT_BUILD__ === true);

export function grantedMemory() {
  if (!memoryBuild) return;
  const bridge = window.copilotBridge?.decisionMemory;
  if (bridge && typeof bridge.list === 'function' && typeof bridge.detail === 'function' &&
      typeof bridge.requestChange === 'function' && typeof bridge.cancel === 'function' &&
      typeof bridge.checkResult === 'function' && typeof bridge.openCleanup === 'function') {
    return bridge;
  }
}
