import type { AudioDevicesResponse } from '../types/contract';

/** Never present an unrelated output as the selected loopback device. */
export function guideOutput(devices: AudioDevicesResponse | null | undefined, selected: string) {
  if (!devices || devices.is_mock || devices.backend === 'mock') return undefined;
  const id = selected.trim() || 'default';
  return devices.outputs.find(output => output.id === id)
    ?? (id === 'default' ? devices.outputs.find(output => output.is_default) : undefined);
}
