import * as fs from 'node:fs';
import * as path from 'node:path';
import type {
  RuntimeSecretsPayload,
  SecretClearTarget,
  SecretStatus,
  SecretUpdatePayload,
} from './types';

export interface SecretCryptoProvider {
  isEncryptionAvailable(): boolean;
  encryptString(plainText: string): Buffer;
  decryptString(encrypted: Buffer): string;
}

interface EncryptedEnvelope {
  version: 1;
  algorithm: 'electron-safeStorage';
  ciphertext: string;
}

export interface SecretBundle {
  asr?: {
    secret_id: string;
    secret_key: string;
  };
  llm_keys: Record<string, string>;
  embedding_api_key?: string;
  proxy_password?: string;
}

export function createElectronCryptoProvider(safeStorageImpl: {
  isEncryptionAvailable(): boolean;
  encryptString(plainText: string): Buffer;
  decryptString(encrypted: Buffer): string;
}): SecretCryptoProvider {
  return {
    isEncryptionAvailable: () => safeStorageImpl.isEncryptionAvailable(),
    encryptString: (plainText: string) => safeStorageImpl.encryptString(plainText),
    decryptString: (encrypted: Buffer) => safeStorageImpl.decryptString(encrypted),
  };
}

function createEmptyBundle(): SecretBundle {
  return {
    llm_keys: {},
  };
}

function normalizeBundle(raw: unknown): SecretBundle {
  if (!raw || typeof raw !== 'object') {
    return createEmptyBundle();
  }
  const obj = raw as Record<string, unknown>;
  const bundle: SecretBundle = { llm_keys: {} };

  if (obj.asr && typeof obj.asr === 'object') {
    const asrObj = obj.asr as Record<string, unknown>;
    const secretId = typeof asrObj.secret_id === 'string' ? asrObj.secret_id.trim() : '';
    const secretKey = typeof asrObj.secret_key === 'string' ? asrObj.secret_key.trim() : '';
    if (secretId && secretKey) {
      bundle.asr = { secret_id: secretId, secret_key: secretKey };
    }
  }

  if (obj.llm_keys && typeof obj.llm_keys === 'object') {
    for (const [profileId, apiKey] of Object.entries(obj.llm_keys as Record<string, unknown>)) {
      if (typeof apiKey === 'string' && apiKey.trim().length > 0) {
        bundle.llm_keys[profileId] = apiKey.trim();
      }
    }
  }

  if (typeof obj.embedding_api_key === 'string' && obj.embedding_api_key.trim().length > 0) {
    bundle.embedding_api_key = obj.embedding_api_key.trim();
  }
  if (typeof obj.proxy_password === 'string' && obj.proxy_password.trim().length > 0) {
    bundle.proxy_password = obj.proxy_password.trim();
  }

  return bundle;
}

/**
 * Encrypted secret store backed by Electron safeStorage (Windows DPAPI).
 * Fail-closed: refuses to persist plaintext if OS encryption is unavailable.
 */
export class SecretStore {
  private readonly filePath: string;
  private readonly cryptoProvider: SecretCryptoProvider;
  private cache: SecretBundle | null = null;

  constructor(filePath: string, cryptoProvider: SecretCryptoProvider) {
    this.filePath = filePath;
    this.cryptoProvider = cryptoProvider;
  }

  isEncryptionAvailable(): boolean {
    return this.cryptoProvider.isEncryptionAvailable();
  }

  load(): SecretBundle {
    if (this.cache) {
      return this.cloneBundle(this.cache);
    }

    if (!fs.existsSync(this.filePath)) {
      this.cache = createEmptyBundle();
      return this.cloneBundle(this.cache);
    }

    if (!this.cryptoProvider.isEncryptionAvailable()) {
      throw new Error(
        'OS credential encryption (safeStorage/DPAPI) is unavailable; cannot decrypt stored secrets.',
      );
    }

    const rawText = fs.readFileSync(this.filePath, 'utf8');
    let envelope: Partial<EncryptedEnvelope>;
    try {
      envelope = JSON.parse(rawText) as Partial<EncryptedEnvelope>;
    } catch {
      throw new Error('Encrypted secret store file is corrupted (invalid envelope JSON).');
    }

    if (
      envelope.version !== 1 ||
      envelope.algorithm !== 'electron-safeStorage' ||
      typeof envelope.ciphertext !== 'string' ||
      envelope.ciphertext.length === 0
    ) {
      throw new Error('Encrypted secret store file has invalid or unencrypted format.');
    }

    const encryptedBuf = Buffer.from(envelope.ciphertext, 'base64');
    const plainJson = this.cryptoProvider.decryptString(encryptedBuf);
    let parsed: unknown;
    try {
      parsed = JSON.parse(plainJson);
    } catch {
      throw new Error('Decrypted secret payload is invalid JSON.');
    }

    this.cache = normalizeBundle(parsed);
    return this.cloneBundle(this.cache);
  }

  save(bundle: SecretBundle): void {
    if (!this.cryptoProvider.isEncryptionAvailable()) {
      throw new Error(
        'OS credential encryption (safeStorage/DPAPI) is unavailable; refusing to persist plaintext secrets.',
      );
    }

    const normalized = normalizeBundle(bundle);
    const plainJson = JSON.stringify(normalized);
    const encryptedBuf = this.cryptoProvider.encryptString(plainJson);

    const envelope: EncryptedEnvelope = {
      version: 1,
      algorithm: 'electron-safeStorage',
      ciphertext: encryptedBuf.toString('base64'),
    };

    const dir = path.dirname(this.filePath);
    fs.mkdirSync(dir, { recursive: true });

    const tmpPath = `${this.filePath}.${process.pid}.${Date.now()}.tmp`;
    fs.writeFileSync(tmpPath, JSON.stringify(envelope, null, 2), {
      encoding: 'utf8',
      mode: 0o600,
    });
    fs.renameSync(tmpPath, this.filePath);

    this.cache = this.cloneBundle(normalized);
  }

  updateSecrets(patch: SecretUpdatePayload): SecretBundle {
    const current = this.loadSafeForWrite();

    if (patch.asr !== undefined) {
      const secretId = patch.asr.secret_id.trim();
      const secretKey = patch.asr.secret_key.trim();
      if (secretId && secretKey) {
        current.asr = { secret_id: secretId, secret_key: secretKey };
      } else if (!secretId && !secretKey) {
        delete current.asr;
      }
    }

    if (patch.llm_keys !== undefined) {
      for (const [profileId, apiKey] of Object.entries(patch.llm_keys)) {
        const trimmed = apiKey.trim();
        if (trimmed) {
          current.llm_keys[profileId] = trimmed;
        }
      }
    }

    if (patch.embedding_api_key !== undefined) {
      const trimmed = patch.embedding_api_key.trim();
      if (trimmed) {
        current.embedding_api_key = trimmed;
      }
    }

    if (patch.proxy_password !== undefined) {
      const trimmed = patch.proxy_password.trim();
      if (trimmed) {
        current.proxy_password = trimmed;
      } else {
        delete current.proxy_password;
      }
    }

    this.save(current);
    return this.cloneBundle(current);
  }

  clearSecret(target: SecretClearTarget): SecretBundle {
    const current = this.loadSafeForWrite();

    if (target.scope === 'asr') {
      delete current.asr;
    } else if (target.scope === 'llm') {
      delete current.llm_keys[target.profileId];
    } else if (target.scope === 'embedding') {
      delete current.embedding_api_key;
    } else if (target.scope === 'proxy') {
      delete current.proxy_password;
    }

    this.save(current);
    return this.cloneBundle(current);
  }

  getStatus(): SecretStatus {
    const encryptionAvailable = this.isEncryptionAvailable();
    if (!encryptionAvailable) {
      return {
        encryptionAvailable: false,
        asrConfigured: false,
        llmKeyProfileIds: [],
        embeddingConfigured: false,
        proxyPasswordConfigured: false,
      };
    }

    const bundle = this.load();
    return {
      encryptionAvailable: true,
      asrConfigured: Boolean(bundle.asr?.secret_id && bundle.asr?.secret_key),
      llmKeyProfileIds: Object.keys(bundle.llm_keys),
      embeddingConfigured: Boolean(bundle.embedding_api_key),
      proxyPasswordConfigured: Boolean(bundle.proxy_password),
    };
  }

  toRuntimeSecretsPayload(): RuntimeSecretsPayload {
    const bundle = this.load();
    return {
      asr: bundle.asr ? { ...bundle.asr } : null,
      llm_keys: { ...bundle.llm_keys },
      embedding_api_key: bundle.embedding_api_key ?? null,
      proxy_password: bundle.proxy_password ?? null,
    };
  }

  clearCache(): void {
    this.cache = null;
  }

  private loadSafeForWrite(): SecretBundle {
    if (!fs.existsSync(this.filePath)) {
      return createEmptyBundle();
    }
    return this.load();
  }

  private cloneBundle(bundle: SecretBundle): SecretBundle {
    return {
      asr: bundle.asr ? { ...bundle.asr } : undefined,
      llm_keys: { ...bundle.llm_keys },
      embedding_api_key: bundle.embedding_api_key,
      proxy_password: bundle.proxy_password,
    };
  }
}
