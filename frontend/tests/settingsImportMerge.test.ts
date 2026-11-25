// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { mergeImportedSettingsPreservingMachineConfig } from '../electron/settingsImportMerge';

const IMPORTED = {
  audio: { mic_enabled: false },
  asr: {
    provider: 'dashscope',
    app_id: '',
    engine: 'paraformer-realtime-v2',
    hotwords_enabled: true,
  },
  llm: {
    primary_profile_id: 'imported-qwen',
    fallback_profile_id: null,
    profiles: [
      {
        id: 'imported-qwen',
        name: 'Imported Qwen',
        provider: 'qwen',
        base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
        model: 'qwen-plus',
      },
    ],
  },
  embedding: {
    provider: 'qwen',
    base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    model: 'text-embedding-v4',
  },
  explain: {
    verbosity: 'standard' as const,
    explain_self: false,
    pause_seconds: 2,
    max_chars: 150,
    max_seconds: 45,
  },
};

describe('settings import machine-local merge', () => {
  it('preserves target audio device IDs and target network/proxy configuration', () => {
    const target = {
      audio: {
        output_device_id: 'target-loopback-42',
        input_device_id: 'target-mic-43',
        mic_enabled: true,
      },
      network: {
        mode: 'custom',
        proxy_url: 'http://proxy.target.local:7890',
        proxy_username: 'target-user',
        no_proxy: 'localhost,127.0.0.1,.target.internal',
        has_proxy_password: true,
      },
      asr: {},
    };

    const merged = mergeImportedSettingsPreservingMachineConfig(
      {
        ...IMPORTED,
        network: { proxy_url: 'http://source-machine-proxy:9999' },
      } as typeof IMPORTED,
      target,
    );
    expect(merged.audio).toEqual({
      output_device_id: 'target-loopback-42',
      input_device_id: 'target-mic-43',
      mic_enabled: false,
    });
    expect(merged.network).toEqual(target.network);
    expect(merged.llm).toEqual(IMPORTED.llm);
    expect(merged.embedding).toEqual(IMPORTED.embedding);
    expect(JSON.stringify(merged)).not.toContain('source-machine-proxy');
  });

  it('does not invent network settings when target backend has none', () => {
    const merged = mergeImportedSettingsPreservingMachineConfig(IMPORTED, {
      audio: { output_device_id: 'default', input_device_id: 'default' },
    });
    expect(merged).not.toHaveProperty('network');
  });
});
