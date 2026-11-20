import { contextBridge, ipcRenderer, type IpcRendererEvent } from 'electron';
import {
  IPC_CHANNELS,
  type AppStatusSnapshot,
  type BackendConnectionInfo,
  type CopilotBridgeApi,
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
};

contextBridge.exposeInMainWorld('copilotBridge', copilotBridge);
