import type { CopilotBridgeApi } from '../types/bridge';

export function getCopilotBridge(): CopilotBridgeApi | null {
  if (typeof window === 'undefined' || !window.copilotBridge) {
    return null;
  }
  return window.copilotBridge;
}

export function requireCopilotBridge(): CopilotBridgeApi {
  const bridge = getCopilotBridge();
  if (!bridge) {
    throw new Error(
      'window.copilotBridge 不可用：请在 Electron 桌面端内运行以使用安全密钥存储与本地后端守护功能。',
    );
  }
  return bridge;
}
