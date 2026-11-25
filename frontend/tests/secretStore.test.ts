// @vitest-environment node
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import {
  SecretStore,
  type SecretCryptoProvider,
} from '../electron/secretStore';

/**
 * Deterministic AES-256-GCM test provider that mirrors Electron safeStorage's
 * encryptString/decryptString contract so tests run in headless CI without Electron.
 */
function createTestAesCryptoProvider(available = true): SecretCryptoProvider {
  const key = crypto.createHash('sha256').update('test-dpapi-key-material').digest();
  return {
    isEncryptionAvailable: () => available,
    encryptString: (plainText: string) => {
      const iv = crypto.randomBytes(12);
      const cipher = crypto.createCipheriv('aes-256-gcm', key, iv);
      const encrypted = Buffer.concat([cipher.update(plainText, 'utf8'), cipher.final()]);
      const tag = cipher.getAuthTag();
      return Buffer.concat([iv, tag, encrypted]);
    },
    decryptString: (blob: Buffer) => {
      const iv = blob.subarray(0, 12);
      const tag = blob.subarray(12, 28);
      const ciphertext = blob.subarray(28);
      const decipher = crypto.createDecipheriv('aes-256-gcm', key, iv);
      decipher.setAuthTag(tag);
      return Buffer.concat([decipher.update(ciphertext), decipher.final()]).toString('utf8');
    },
  };
}

describe('SecretStore (safeStorage / DPAPI abstraction)', () => {
  let tmpDir: string;
  let storeFile: string;

  beforeEach(() => {
    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'mc-secret-store-'));
    storeFile = path.join(tmpDir, 'secrets.enc');
  });

  afterEach(() => {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  it('encrypts secrets on disk with ZERO plaintext leakage and decrypts cleanly on reload', () => {
    const cryptoProvider = createTestAesCryptoProvider(true);
    const store = new SecretStore(storeFile, cryptoProvider);

    const secretId = 'AKID-TENCENT-SUPER-SECRET-9988';
    const secretKey = 'TENCENT-SECRET-KEY-XYZ-7766';
    const deepseekKey = 'sk-deepseek-live-secret-abcdef123456';
    const embedKey = 'sk-embedding-secret-999999';
    const proxyPass = 'proxy-dpapi-only-secret-445566';

    store.updateSecrets({
      asr: { secret_id: secretId, secret_key: secretKey },
      llm_keys: { 'deepseek-1': deepseekKey },
      embedding_api_key: embedKey,
      proxy_password: proxyPass,
    });

    // Verify raw file on disk contains ZERO plaintext secrets
    expect(fs.existsSync(storeFile)).toBe(true);
    const rawDiskText = fs.readFileSync(storeFile, 'utf8');
    expect(rawDiskText).not.toContain(secretId);
    expect(rawDiskText).not.toContain(secretKey);
    expect(rawDiskText).not.toContain(deepseekKey);
    expect(rawDiskText).not.toContain(embedKey);
    expect(rawDiskText).not.toContain(proxyPass);

    const envelope = JSON.parse(rawDiskText) as {
      version: number;
      algorithm: string;
      ciphertext: string;
    };
    expect(envelope.version).toBe(1);
    expect(envelope.algorithm).toBe('electron-safeStorage');
    const decodedCiphertext = Buffer.from(envelope.ciphertext, 'base64').toString('utf8');
    expect(decodedCiphertext).not.toContain(deepseekKey);
    expect(decodedCiphertext).not.toContain(secretKey);

    // Reload from a brand-new instance (simulating app restart)
    const reloadedStore = new SecretStore(storeFile, cryptoProvider);
    const runtimePayload = reloadedStore.toRuntimeSecretsPayload();
    expect(runtimePayload).toEqual({
      asr: { secret_id: secretId, secret_key: secretKey },
      llm_keys: { 'deepseek-1': deepseekKey },
      embedding_api_key: embedKey,
      proxy_password: proxyPass,
    });

    // getStatus never exposes secret values
    const status = reloadedStore.getStatus();
    expect(status).toEqual({
      encryptionAvailable: true,
      asrConfigured: true,
      llmKeyProfileIds: ['deepseek-1'],
      embeddingConfigured: true,
      proxyPasswordConfigured: true,
    });
  });

  it('supports clearing individual secrets while preserving others', () => {
    const cryptoProvider = createTestAesCryptoProvider(true);
    const store = new SecretStore(storeFile, cryptoProvider);

    store.updateSecrets({
      asr: { secret_id: 'id-1', secret_key: 'key-1' },
      llm_keys: { 'deepseek-1': 'sk-1', 'qwen-1': 'sk-2' },
      embedding_api_key: 'sk-embed',
      proxy_password: 'proxy-pass-1',
    });

    store.clearSecret({ scope: 'llm', profileId: 'deepseek-1' });
    store.clearSecret({ scope: 'embedding' });
    store.clearSecret({ scope: 'proxy' });

    store.clearCache();
    expect(store.toRuntimeSecretsPayload()).toEqual({
      asr: { secret_id: 'id-1', secret_key: 'key-1' },
      llm_keys: { 'qwen-1': 'sk-2' },
      embedding_api_key: null,
      proxy_password: null,
    });
  });

  it('is fail-closed when OS encryption is unavailable (never writes plaintext)', () => {
    const unavailableCrypto = createTestAesCryptoProvider(false);
    const store = new SecretStore(storeFile, unavailableCrypto);

    expect(() =>
      store.updateSecrets({
        llm_keys: { 'deepseek-1': 'sk-never-write-plaintext' },
      }),
    ).toThrow(/refusing to persist plaintext/i);

    expect(fs.existsSync(storeFile)).toBe(false);
  });

  it('rejects tampered or plaintext files on disk', () => {
    const cryptoProvider = createTestAesCryptoProvider(true);
    fs.writeFileSync(
      storeFile,
      JSON.stringify({ llm_keys: { bad: 'sk-plaintext' } }),
      'utf8',
    );

    const store = new SecretStore(storeFile, cryptoProvider);
    expect(() => store.load()).toThrow(/invalid or unencrypted format/i);
  });
});
