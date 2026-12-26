import { ipcRenderer } from 'electron';
import { allowed, type DecisionMemory } from './decisionMemoryTypes';

async function invoke<T>(method: keyof DecisionMemory, input?: unknown): Promise<T> {
  if (!allowed(method, input)) throw Error('Invalid request');
  const result = await ipcRenderer.invoke('j4:' + method, input);
  if (result?.ok !== true) throw Error('Unavailable');
  return result.value;
}
export const decisionMemory: DecisionMemory = {
  list: input => invoke('list', input),
  detail: input => invoke('detail', input),
  requestChange: input => invoke('requestChange', input),
  cancel: input => invoke('cancel', input),
  checkResult: input => invoke('checkResult', input),
  openCleanup: () => invoke('openCleanup'),
};
