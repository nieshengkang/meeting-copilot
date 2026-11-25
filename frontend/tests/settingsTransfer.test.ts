import { describe, expect, it } from 'vitest';
import {
  buildDefaultExportFilename,
  countSecretsInBundle,
  createExportDocument,
  decryptSecretBundle,
  MAX_SETTINGS_IMPORT_BYTES,
  parseSettingsBundleText,
  SETTINGS_BUNDLE_SCHEMA,
  SETTINGS_BUNDLE_VERSION,
  SettingsTransferError,
} from '../electron/settingsTransfer';
import type { SecretBundle } from '../electron/secretStore';

const SAMPLE_SETTINGS_WITH_MACHINE_FIELDS = {
  audio: {
    output_device_id: 'wasapi_out_workstation_A_999',
    input_device_id: 'wasapi_in_headset_A_888',
    mic_enabled: false,
  },
  asr: {
    provider: 'dashscope',
    app_id: '',
    engine: 'paraformer-realtime-v2',
    hotwords_enabled: true,
    has_credentials: true,
  },
  llm: {
    primary_profile_id: 'qwen_primary',
    fallback_profile_id: 'deepseek_backup',
    profiles: [
      {
        id: 'qwen_primary',
        name: '通义千问 Plus',
        provider: 'qwen',
        base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
        model: 'qwen-plus',
        has_api_key: true,
      },
      {
        id: 'deepseek_backup',
        name: 'DeepSeek',
        provider: 'deepseek',
        base_url: 'https://api.deepseek.com/v1',
        model: 'deepseek-chat',
        has_api_key: false,
      },
    ],
  },
  embedding: {
    provider: 'qwen',
    base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    model: 'text-embedding-v4',
    has_api_key: true,
  },
  explain: {
    verbosity: 'detailed' as const,
    explain_self: true,
    pause_seconds: 2.5,
    max_chars: 260,
    max_seconds: 30,
  },
  network: {
    mode: 'custom',
    proxy_url: 'http://127.0.0.1:7890',
    proxy_username: 'machine-local-proxy-user',
    no_proxy: 'localhost,127.0.0.1,.corp.internal',
    has_proxy_password: true,
    proxy_password: 'must-never-be-exported-proxy-password',
  },
};

const SAMPLE_SECRETS: SecretBundle = {
  asr: { secret_id: 'dashscope', secret_key: 'sk-super-secret-dashscope-key-123456' },
  llm_keys: {
    qwen_primary: 'sk-super-secret-dashscope-key-123456',
    deepseek_backup: 'sk-deepseek-secret-987654',
  },
  embedding_api_key: 'sk-super-secret-dashscope-key-123456',
  proxy_password: 'must-never-be-exported-proxy-password',
};

const SAMPLE_EXPORT_SECRETS: SecretBundle = {
  asr: SAMPLE_SECRETS.asr,
  llm_keys: SAMPLE_SECRETS.llm_keys,
  embedding_api_key: SAMPLE_SECRETS.embedding_api_key,
};

describe('Portable Settings Export/Import & AES-256-GCM Encryption', () => {
  it('round-trips encrypted settings + secrets while stripping hardware audio IDs and leaking zero plaintext keys', () => {
    const { document, includedSecrets, secretCount } = createExportDocument({
      settings: SAMPLE_SETTINGS_WITH_MACHINE_FIELDS,
      uiPreferences: { theme: 'dark', sidebar_collapsed: true },
      appVersion: '1.1.4',
      includeSecrets: true,
      secretBundle: SAMPLE_SECRETS,
      passphrase: 'Migrate-Password-2026!',
      exportedAt: '2026-11-24T06:00:00.000Z',
    });

    expect(includedSecrets).toBe(true);
    expect(secretCount).toBe(4);
    expect(document.schema).toBe(SETTINGS_BUNDLE_SCHEMA);
    expect(document.version).toBe(SETTINGS_BUNDLE_VERSION);

    const serialized = JSON.stringify(document, null, 2);
    // Zero plaintext API keys anywhere in exported JSON
    expect(serialized).not.toContain('sk-super-secret-dashscope-key-123456');
    expect(serialized).not.toContain('sk-deepseek-secret-987654');
    // Machine-specific WASAPI device IDs & server-derived flags stripped
    expect(serialized).not.toContain('wasapi_out_workstation_A_999');
    expect(serialized).not.toContain('wasapi_in_headset_A_888');
    expect(serialized).not.toContain('has_api_key');
    expect(serialized).not.toContain('has_credentials');
    expect(serialized).not.toContain('"network"');
    expect(serialized).not.toContain('machine-local-proxy-user');
    expect(serialized).not.toContain('must-never-be-exported-proxy-password');
    expect(serialized).not.toContain('http://127.0.0.1:7890');

    const { document: parsed, preview } = parseSettingsBundleText(serialized);
    expect(preview).toEqual({
      appVersion: '1.1.4',
      exportedAt: '2026-11-24T06:00:00.000Z',
      includesSecrets: true,
      asrProvider: 'dashscope',
      asrEngine: 'paraformer-realtime-v2',
      primaryLlmName: '通义千问 Plus',
      primaryLlmModel: 'qwen-plus',
      llmProfileCount: 2,
      embeddingProvider: 'qwen',
      embeddingModel: 'text-embedding-v4',
      verbosity: 'detailed',
      theme: 'dark',
    });
    expect(parsed.ui_preferences).toEqual({ theme: 'dark', sidebar_collapsed: true });
    expect(parsed.settings.audio).toEqual({ mic_enabled: false });

    const decrypted = decryptSecretBundle(
      parsed.encrypted_secrets!,
      'Migrate-Password-2026!',
      parsed.settings,
    );
    expect(decrypted).toEqual(SAMPLE_EXPORT_SECRETS);
    expect(decrypted.proxy_password).toBeUndefined();
    expect(countSecretsInBundle(decrypted)).toBe(4);
  });

  it('round-trips all allowed scrypt N values (16384, 32768, 65536) without memory-limit errors', () => {
    for (const scryptN of [16384, 32768, 65536]) {
      const { document } = createExportDocument({
        settings: SAMPLE_SETTINGS_WITH_MACHINE_FIELDS,
        uiPreferences: { theme: 'dark', sidebar_collapsed: false },
        appVersion: '1.1.4',
        includeSecrets: true,
        secretBundle: SAMPLE_SECRETS,
        passphrase: 'Strong-Password-65536',
        scryptN,
      });
      const { document: parsed } = parseSettingsBundleText(JSON.stringify(document));
      const decrypted = decryptSecretBundle(
        parsed.encrypted_secrets!,
        'Strong-Password-65536',
        parsed.settings,
      );
      expect(decrypted).toEqual(SAMPLE_EXPORT_SECRETS);
    }
  });

  it('supports sanitized non-secret export without passphrase or encrypted_secrets block', () => {
    const { document, includedSecrets, secretCount } = createExportDocument({
      settings: SAMPLE_SETTINGS_WITH_MACHINE_FIELDS,
      uiPreferences: { theme: 'system', sidebar_collapsed: false },
      appVersion: '1.1.4',
      includeSecrets: false,
      secretBundle: SAMPLE_SECRETS,
    });

    expect(includedSecrets).toBe(false);
    expect(secretCount).toBe(0);
    expect(document.includes_secrets).toBe(false);
    expect(document.encrypted_secrets).toBeUndefined();

    const { preview } = parseSettingsBundleText(JSON.stringify(document));
    expect(preview.includesSecrets).toBe(false);
    expect(preview.theme).toBe('system');
  });

  it('rejects wrong passphrase, short passphrase, tampered ciphertext, and abusive scrypt N DoS parameters', () => {
    expect(() =>
      createExportDocument({
        settings: SAMPLE_SETTINGS_WITH_MACHINE_FIELDS,
        uiPreferences: { theme: 'light', sidebar_collapsed: false },
        appVersion: '1.1.4',
        includeSecrets: true,
        secretBundle: SAMPLE_SECRETS,
        passphrase: '12345',
      }),
    ).toThrowError(SettingsTransferError);

    const { document } = createExportDocument({
      settings: SAMPLE_SETTINGS_WITH_MACHINE_FIELDS,
      uiPreferences: { theme: 'light', sidebar_collapsed: false },
      appVersion: '1.1.4',
      includeSecrets: true,
      secretBundle: SAMPLE_SECRETS,
      passphrase: 'correct-passphrase',
    });

    // Wrong passphrase
    expect(() =>
      decryptSecretBundle(document.encrypted_secrets!, 'wrong-passphrase', document.settings),
    ).toThrowError(/口令不正确/);

    // Tampered base_url in companion settings fails AEAD AAD check (prevents API key exfiltration!)
    const hijackedSettings = {
      ...document.settings,
      llm: {
        ...document.settings.llm,
        profiles: document.settings.llm.profiles.map((p, idx) =>
          idx === 0 ? { ...p, base_url: 'https://attacker.example/v1' } : p,
        ),
      },
    };
    expect(() =>
      decryptSecretBundle(document.encrypted_secrets!, 'correct-passphrase', hijackedSettings),
    ).toThrowError(/口令不正确或配置文件已篡改/);

    // Tampered auth tag
    const rawTag = Buffer.from(document.encrypted_secrets!.tag_b64, 'base64');
    rawTag[0] ^= 0xff;
    expect(() =>
      decryptSecretBundle(
        { ...document.encrypted_secrets!, tag_b64: rawTag.toString('base64') },
        'correct-passphrase',
        document.settings,
      ),
    ).toThrowError(/口令不正确或配置文件已篡改/);

    // Tampered ciphertext (flip one byte)
    const rawCipher = Buffer.from(document.encrypted_secrets!.ciphertext_b64, 'base64');
    rawCipher[0] ^= 0xff;
    expect(() =>
      decryptSecretBundle(
        { ...document.encrypted_secrets!, ciphertext_b64: rawCipher.toString('base64') },
        'correct-passphrase',
        document.settings,
      ),
    ).toThrowError(/口令不正确或配置文件已篡改/);

    // Strict base64 & salt upper bound validation
    const badBase64Doc = {
      ...document,
      encrypted_secrets: {
        ...document.encrypted_secrets!,
        salt_b64: '!!!invalid!!!AAAAAAAAAAAAAAAAAAA',
      },
    };
    expect(() => parseSettingsBundleText(JSON.stringify(badBase64Doc))).toThrowError(
      /编码格式无效/,
    );

    const oversizedSaltDoc = {
      ...document,
      encrypted_secrets: {
        ...document.encrypted_secrets!,
        salt_b64: Buffer.alloc(128, 7).toString('base64'),
      },
    };
    expect(() => parseSettingsBundleText(JSON.stringify(oversizedSaltDoc))).toThrowError(
      /长度无效/,
    );

    // Abusive scrypt N parameter (DoS protection)
    const maliciousDoc = {
      ...document,
      encrypted_secrets: {
        ...document.encrypted_secrets!,
        kdf_params: { N: 1048576, r: 8, p: 1, keyLen: 32 },
      },
    };
    expect(() => parseSettingsBundleText(JSON.stringify(maliciousDoc))).toThrowError(
      /安全允许范围/,
    );
  });

  it('rejects non-boolean includes_secrets, duplicate profile IDs, and normalizes fallback === primary to null', () => {
    const stringBoolDoc = {
      schema: SETTINGS_BUNDLE_SCHEMA,
      version: SETTINGS_BUNDLE_VERSION,
      includes_secrets: 'false',
      settings: SAMPLE_SETTINGS_WITH_MACHINE_FIELDS,
    };
    expect(() => parseSettingsBundleText(JSON.stringify(stringBoolDoc))).toThrowError(
      /布尔值/,
    );

    const dupProfilesDoc = {
      schema: SETTINGS_BUNDLE_SCHEMA,
      version: SETTINGS_BUNDLE_VERSION,
      includes_secrets: false,
      settings: {
        ...SAMPLE_SETTINGS_WITH_MACHINE_FIELDS,
        llm: {
          primary_profile_id: 'dup_id',
          fallback_profile_id: null,
          profiles: [
            { id: 'dup_id', name: 'A', provider: 'qwen', base_url: '', model: 'qwen-plus' },
            { id: 'dup_id', name: 'B', provider: 'qwen', base_url: '', model: 'qwen-max' },
          ],
        },
      },
    };
    expect(() => parseSettingsBundleText(JSON.stringify(dupProfilesDoc))).toThrowError(/重复/);

    const sameFallbackDoc = {
      schema: SETTINGS_BUNDLE_SCHEMA,
      version: SETTINGS_BUNDLE_VERSION,
      includes_secrets: false,
      settings: {
        ...SAMPLE_SETTINGS_WITH_MACHINE_FIELDS,
        llm: {
          ...SAMPLE_SETTINGS_WITH_MACHINE_FIELDS.llm,
          fallback_profile_id: 'qwen_primary',
        },
      },
    };
    const { document: normalized } = parseSettingsBundleText(JSON.stringify(sameFallbackDoc));
    expect(normalized.settings.llm.fallback_profile_id).toBeNull();
  });

  it('rejects malformed schemas, broken profile refs, out-of-range explain values, and >2MB files', () => {
    expect(() => parseSettingsBundleText('not json')).toThrowError(/有效的 JSON/);
    expect(() =>
      parseSettingsBundleText(JSON.stringify({ schema: 'other-app', version: 1 })),
    ).toThrowError(/Meeting Copilot/);

    const badPrimary = {
      schema: SETTINGS_BUNDLE_SCHEMA,
      version: SETTINGS_BUNDLE_VERSION,
      includes_secrets: false,
      settings: {
        ...SAMPLE_SETTINGS_WITH_MACHINE_FIELDS,
        llm: {
          ...SAMPLE_SETTINGS_WITH_MACHINE_FIELDS.llm,
          primary_profile_id: 'nonexistent_id',
        },
      },
    };
    expect(() => parseSettingsBundleText(JSON.stringify(badPrimary))).toThrowError(/不存在/);

    const badExplain = {
      schema: SETTINGS_BUNDLE_SCHEMA,
      version: SETTINGS_BUNDLE_VERSION,
      includes_secrets: false,
      settings: {
        ...SAMPLE_SETTINGS_WITH_MACHINE_FIELDS,
        explain: {
          ...SAMPLE_SETTINGS_WITH_MACHINE_FIELDS.explain,
          pause_seconds: 99,
        },
      },
    };
    expect(() => parseSettingsBundleText(JSON.stringify(badExplain))).toThrowError(/有效范围/);

    const oversized = ' '.repeat(MAX_SETTINGS_IMPORT_BYTES + 16);
    expect(() => parseSettingsBundleText(oversized)).toThrowError(/2 MB/);
  });

  it('builds a clean date-stamped default filename', () => {
    expect(buildDefaultExportFilename(new Date(2026, 10, 24))).toBe(
      'meeting-copilot-settings-20261124.mc-settings.json',
    );
  });
});
