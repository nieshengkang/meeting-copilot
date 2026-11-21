import { contextBridge, ipcRenderer, type IpcRendererEvent } from 'electron';
import {
  IPC_CHANNELS,
  type AppStatusSnapshot,
  type BackendConnectionInfo,
  type CopilotBridgeApi,
  type FloatingWindowOptionsPatch,
  type FloatingWindowState,
  type SecretClearTarget,
  type SecretStatus,
  type SecretSyncResult,
  type SecretUpdatePayload,
} from './types';

const copilotBridge: CopilotBridgeApi = {
  getBackendConnection: () =>
    ipcRenderer.invoke(IPC_CHANNELS.GET_BACKEND_CONNECTION) as Promise<BackendConnectionInfo>,

  getAppStatus: () =>
    ipcRenderer.invoke(IPC_CHANNELS.GET_APP_STATUS) as Promise<AppStatusSnapshot>,

  getSecretStatus: () =>
    ipcRenderer.invoke(IPC_CHANNELS.GET_SECRET_STATUS) as Promise<SecretStatus>,

  saveSecrets: (patch: SecretUpdatePayload) =>
    ipcRenderer.invoke(IPC_CHANNELS.SAVE_SECRETS, patch) as Promise<SecretSyncResult>,

  clearSecret: (target: SecretClearTarget) =>
    ipcRenderer.invoke(IPC_CHANNELS.CLEAR_SECRET, target) as Promise<SecretSyncResult>,

  restartBackend: () =>
    ipcRenderer.invoke(IPC_CHANNELS.RESTART_BACKEND) as Promise<BackendConnectionInfo>,

  onBackendStatusChange: (callback: (status: AppStatusSnapshot) => void) => {
    const handler = (_event: IpcRendererEvent, status: AppStatusSnapshot) => {
      callback(status);
    };
    ipcRenderer.on(IPC_CHANNELS.BACKEND_STATUS_CHANGED, handler);
    return () => {
      ipcRenderer.removeListener(IPC_CHANNELS.BACKEND_STATUS_CHANGED, handler);
    };
  },

  toggleFloatingWindow: () =>
    ipcRenderer.invoke(IPC_CHANNELS.TOGGLE_FLOATING_WINDOW) as Promise<FloatingWindowState>,

  setFloatingWindowOptions: (opts: FloatingWindowOptionsPatch) =>
    ipcRenderer.invoke(
      IPC_CHANNELS.SET_FLOATING_WINDOW_OPTIONS,
      opts,
    ) as Promise<FloatingWindowState>,

  getFloatingWindowState: () =>
    ipcRenderer.invoke(IPC_CHANNELS.GET_FLOATING_WINDOW_STATE) as Promise<FloatingWindowState>,
};

contextBridge.exposeInMainWorld('copilotBridge', copilotBridge);
