import type { PortableAppSettings } from './types';

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

/**
 * Builds the backend PUT payload for an imported portable settings document.
 * Hardware audio device IDs and the entire network/proxy object always come from
 * the target computer, never from the imported file.
 */
export function mergeImportedSettingsPreservingMachineConfig(
  imported: PortableAppSettings,
  currentBackendSettings: Record<string, unknown>,
): Record<string, unknown> {
  const currentAudioRaw = asRecord(currentBackendSettings.audio);
  const preservedOutputId =
    typeof currentAudioRaw.output_device_id === 'string' &&
    currentAudioRaw.output_device_id.trim().length > 0
      ? currentAudioRaw.output_device_id.trim()
      : 'default';
  const preservedInputId =
    typeof currentAudioRaw.input_device_id === 'string' &&
    currentAudioRaw.input_device_id.trim().length > 0
      ? currentAudioRaw.input_device_id.trim()
      : 'default';
  const currentNetwork = asRecord(currentBackendSettings.network);

  return {
    audio: {
      output_device_id: preservedOutputId,
      input_device_id: preservedInputId,
      mic_enabled: imported.audio.mic_enabled,
    },
    asr: { ...imported.asr },
    llm: {
      primary_profile_id: imported.llm.primary_profile_id,
      fallback_profile_id: imported.llm.fallback_profile_id,
      profiles: imported.llm.profiles.map((profile) => ({ ...profile })),
    },
    embedding: { ...imported.embedding },
    explain: { ...imported.explain },
    ...(Object.keys(currentNetwork).length > 0 ? { network: currentNetwork } : {}),
  };
}
