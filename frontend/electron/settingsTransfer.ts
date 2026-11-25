import * as crypto from 'node:crypto';
import type { SecretBundle } from './secretStore';
import type {
  PortableAppSettings,
  PortableUiPreferences,
  SettingsImportPreview,
} from './types';

export const SETTINGS_BUNDLE_SCHEMA = 'meeting-copilot-settings' as const;
export const SETTINGS_BUNDLE_VERSION = 1 as const;
export const MIN_PASSPHRASE_LENGTH = 6;
export const MAX_SETTINGS_IMPORT_BYTES = 2 * 1024 * 1024;

const SCRYPT_N = 16384;
const SCRYPT_R = 8;
const SCRYPT_P = 1;
const SCRYPT_KEY_LEN = 32;
// 128 MiB cap safely covers N=65536, r=8, p=1 (~64.003 MiB) while blocking memory-exhaustion DoS
const SCRYPT_MAXMEM = 128 * 1024 * 1024;
const ALLOWED_SCRYPT_N = new Set([16384, 32768, 65536]);
const STRICT_BASE64_RE = /^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/;
const FORBIDDEN_RECORD_KEYS = new Set(['__proto__', 'constructor', 'prototype']);

export type SettingsTransferErrorCode =
  | 'INVALID_FORMAT'
  | 'FILE_TOO_LARGE'
  | 'PASSPHRASE_TOO_SHORT'
  | 'PASSPHRASE_REQUIRED'
  | 'INVALID_PASSPHRASE';

export class SettingsTransferError extends Error {
  public readonly code: SettingsTransferErrorCode;

  constructor(code: SettingsTransferErrorCode, message: string) {
    super(message);
    this.name = 'SettingsTransferError';
    this.code = code;
  }
}

export interface EncryptedSecretsEnvelope {
  kdf: 'scrypt';
  kdf_params: {
    N: number;
    r: number;
    p: number;
    keyLen: number;
  };
  cipher: 'aes-256-gcm';
  salt_b64: string;
  iv_b64: string;
  tag_b64: string;
  ciphertext_b64: string;
}

export interface PortableSettingsDocument {
  schema: typeof SETTINGS_BUNDLE_SCHEMA;
  version: typeof SETTINGS_BUNDLE_VERSION;
  exported_at: string;
  app_version: string;
  includes_secrets: boolean;
  settings: PortableAppSettings;
  ui_preferences: PortableUiPreferences;
  encrypted_secrets?: EncryptedSecretsEnvelope;
}

function isPlainRecord(val: unknown): val is Record<string, unknown> {
  return Boolean(val && typeof val === 'object' && !Array.isArray(val));
}

function readNonEmptyString(val: unknown, field: string): string {
  if (typeof val !== 'string' || val.trim().length === 0) {
    throw new SettingsTransferError('INVALID_FORMAT', `配置文件字段无效：${field} 不能为空`);
  }
  return val.trim();
}

function readOptionalString(val: unknown): string {
  return typeof val === 'string' ? val.trim() : '';
}

function readNumberInRange(
  val: unknown,
  min: number,
  max: number,
  field: string,
  integerOnly = false,
): number {
  if (typeof val !== 'number' || !Number.isFinite(val)) {
    throw new SettingsTransferError('INVALID_FORMAT', `配置文件字段无效：${field} 必须为数字`);
  }
  const normalized = integerOnly ? Math.round(val) : val;
  if (normalized < min || normalized > max) {
    throw new SettingsTransferError(
      'INVALID_FORMAT',
      `配置文件字段超出有效范围：${field} 需在 ${min} ~ ${max} 之间`,
    );
  }
  return normalized;
}

function decodeStrictBase64(value: unknown, field: string): Buffer {
  const str = readNonEmptyString(value, field);
  if (str.length % 4 !== 0 || !STRICT_BASE64_RE.test(str)) {
    throw new SettingsTransferError('INVALID_FORMAT', `加密字段编码格式无效：${field}`);
  }
  return Buffer.from(str, 'base64');
}

/**
 * Cryptographically binds sanitized settings (including all provider base_urls &
 * profile IDs) to the AES-256-GCM authentication tag so tampering with endpoint
 * URLs in transit fails decryption before any API key is written.
 */
function buildAeadAad(settings?: PortableAppSettings): Buffer {
  const base = `${SETTINGS_BUNDLE_SCHEMA}:v${SETTINGS_BUNDLE_VERSION}`;
  if (!settings) {
    return Buffer.from(base, 'utf8');
  }
  const digest = crypto
    .createHash('sha256')
    .update(JSON.stringify(settings), 'utf8')
    .digest('hex');
  return Buffer.from(`${base}:${digest}`, 'utf8');
}

export function sanitizePortableSettings(raw: unknown): PortableAppSettings {
  if (!isPlainRecord(raw)) {
    throw new SettingsTransferError('INVALID_FORMAT', '配置文件缺少有效的 settings 节点');
  }

  const audioRaw = isPlainRecord(raw.audio) ? raw.audio : {};
  const asrRaw = raw.asr;
  const llmRaw = raw.llm;
  const embeddingRaw = raw.embedding;
  const explainRaw = raw.explain;

  if (!isPlainRecord(asrRaw)) {
    throw new SettingsTransferError('INVALID_FORMAT', '配置文件缺少语音识别（asr）配置');
  }
  if (!isPlainRecord(llmRaw)) {
    throw new SettingsTransferError('INVALID_FORMAT', '配置文件缺少大模型（llm）配置');
  }
  if (!isPlainRecord(embeddingRaw)) {
    throw new SettingsTransferError('INVALID_FORMAT', '配置文件缺少向量模型（embedding）配置');
  }
  if (!isPlainRecord(explainRaw)) {
    throw new SettingsTransferError('INVALID_FORMAT', '配置文件缺少解释分段（explain）配置');
  }

  if (!Array.isArray(llmRaw.profiles) || llmRaw.profiles.length === 0) {
    throw new SettingsTransferError('INVALID_FORMAT', '大模型档案列表（llm.profiles）不能为空');
  }

  const seenIds = new Set<string>();
  const profiles = llmRaw.profiles.map((item, idx) => {
    if (!isPlainRecord(item)) {
      throw new SettingsTransferError('INVALID_FORMAT', `大模型档案 #${idx + 1} 格式无效`);
    }
    const id = readNonEmptyString(item.id, `llm.profiles[${idx}].id`);
    if (FORBIDDEN_RECORD_KEYS.has(id)) {
      throw new SettingsTransferError('INVALID_FORMAT', `大模型档案 ID 非法：${id}`);
    }
    if (seenIds.has(id)) {
      throw new SettingsTransferError('INVALID_FORMAT', `大模型档案 ID 重复：${id}`);
    }
    seenIds.add(id);
    return {
      id,
      name: readNonEmptyString(item.name, `llm.profiles[${idx}].name`),
      provider: readNonEmptyString(item.provider, `llm.profiles[${idx}].provider`),
      base_url: readOptionalString(item.base_url),
      model: readOptionalString(item.model),
    };
  });

  const primaryProfileId = readNonEmptyString(
    llmRaw.primary_profile_id,
    'llm.primary_profile_id',
  );
  if (!seenIds.has(primaryProfileId)) {
    throw new SettingsTransferError(
      'INVALID_FORMAT',
      `主模型 ID「${primaryProfileId}」不存在于模型档案列表中`,
    );
  }

  let fallbackProfileId: string | null = null;
  if (llmRaw.fallback_profile_id !== null && llmRaw.fallback_profile_id !== undefined) {
    const candidate = readOptionalString(llmRaw.fallback_profile_id);
    if (candidate.length > 0) {
      if (!seenIds.has(candidate)) {
        throw new SettingsTransferError(
          'INVALID_FORMAT',
          `备选模型 ID「${candidate}」不存在于模型档案列表中`,
        );
      }
      fallbackProfileId = candidate === primaryProfileId ? null : candidate;
    }
  }

  const verbosity = explainRaw.verbosity;
  if (verbosity !== 'concise' && verbosity !== 'standard' && verbosity !== 'detailed') {
    throw new SettingsTransferError('INVALID_FORMAT', '解释详略档位（explain.verbosity）无效');
  }

  return {
    audio: {
      mic_enabled:
        typeof audioRaw.mic_enabled === 'boolean' ? audioRaw.mic_enabled : true,
    },
    asr: {
      provider: readNonEmptyString(asrRaw.provider, 'asr.provider'),
      app_id: readOptionalString(asrRaw.app_id),
      engine: readNonEmptyString(asrRaw.engine, 'asr.engine'),
      hotwords_enabled:
        typeof asrRaw.hotwords_enabled === 'boolean' ? asrRaw.hotwords_enabled : false,
    },
    llm: {
      primary_profile_id: primaryProfileId,
      fallback_profile_id: fallbackProfileId,
      profiles,
    },
    embedding: {
      provider: readNonEmptyString(embeddingRaw.provider, 'embedding.provider'),
      base_url: readOptionalString(embeddingRaw.base_url),
      model: readOptionalString(embeddingRaw.model),
    },
    explain: {
      verbosity,
      explain_self:
        typeof explainRaw.explain_self === 'boolean' ? explainRaw.explain_self : false,
      pause_seconds: readNumberInRange(explainRaw.pause_seconds, 0.5, 30.0, 'explain.pause_seconds'),
      max_chars: readNumberInRange(explainRaw.max_chars, 20, 2000, 'explain.max_chars', true),
      max_seconds: readNumberInRange(explainRaw.max_seconds, 5, 300, 'explain.max_seconds', true),
    },
  };
}

export function sanitizeUiPreferences(raw: unknown): PortableUiPreferences {
  if (!isPlainRecord(raw)) {
    return { theme: 'light', sidebar_collapsed: false };
  }
  const theme =
    raw.theme === 'light' || raw.theme === 'dark' || raw.theme === 'system'
      ? raw.theme
      : 'light';
  const sidebar_collapsed =
    typeof raw.sidebar_collapsed === 'boolean' ? raw.sidebar_collapsed : false;
  return { theme, sidebar_collapsed };
}

export function countSecretsInBundle(bundle: SecretBundle): number {
  let count = 0;
  if (bundle.asr?.secret_id && bundle.asr?.secret_key) {
    count += 1;
  }
  count += Object.entries(bundle.llm_keys).filter(
    ([profileId, k]) =>
      profileId.trim().length > 0 &&
      !FORBIDDEN_RECORD_KEYS.has(profileId.trim()) &&
      typeof k === 'string' &&
      k.trim().length > 0,
  ).length;
  if (bundle.embedding_api_key && bundle.embedding_api_key.trim().length > 0) {
    count += 1;
  }
  return count;
}

/**
 * Portable settings exports may contain model API keys only. Proxy credentials are
 * machine-local and must never enter the encrypted export envelope.
 */
export function toPortableSecretBundle(bundle: SecretBundle): SecretBundle {
  return {
    ...(bundle.asr ? { asr: { ...bundle.asr } } : {}),
    llm_keys: { ...bundle.llm_keys },
    ...(bundle.embedding_api_key
      ? { embedding_api_key: bundle.embedding_api_key }
      : {}),
  };
}

function normalizeDecryptedSecretBundle(raw: unknown): SecretBundle {
  if (!isPlainRecord(raw)) {
    throw new SettingsTransferError('INVALID_PASSPHRASE', '解密后的密钥结构无效');
  }
  const bundle: SecretBundle = { llm_keys: {} };
  if (isPlainRecord(raw.asr)) {
    const secretId = typeof raw.asr.secret_id === 'string' ? raw.asr.secret_id.trim() : '';
    const secretKey = typeof raw.asr.secret_key === 'string' ? raw.asr.secret_key.trim() : '';
    if (secretId && secretKey) {
      bundle.asr = { secret_id: secretId, secret_key: secretKey };
    }
  }
  if (isPlainRecord(raw.llm_keys)) {
    for (const [rawProfileId, apiKey] of Object.entries(raw.llm_keys)) {
      const profileId = rawProfileId.trim();
      if (
        profileId.length > 0 &&
        !FORBIDDEN_RECORD_KEYS.has(profileId) &&
        typeof apiKey === 'string' &&
        apiKey.trim().length > 0
      ) {
        bundle.llm_keys[profileId] = apiKey.trim();
      }
    }
  }
  if (typeof raw.embedding_api_key === 'string' && raw.embedding_api_key.trim().length > 0) {
    bundle.embedding_api_key = raw.embedding_api_key.trim();
  }
  return bundle;
}

export function encryptSecretBundle(
  bundle: SecretBundle,
  passphrase: string,
  boundSettings?: PortableAppSettings,
  scryptN: number = SCRYPT_N,
): EncryptedSecretsEnvelope {
  if (typeof passphrase !== 'string' || passphrase.length < MIN_PASSPHRASE_LENGTH) {
    throw new SettingsTransferError(
      'PASSPHRASE_TOO_SHORT',
      `迁移口令至少需要 ${MIN_PASSPHRASE_LENGTH} 个字符`,
    );
  }
  if (!ALLOWED_SCRYPT_N.has(scryptN)) {
    throw new SettingsTransferError('INVALID_FORMAT', '加密派生参数超出安全允许范围');
  }

  const salt = crypto.randomBytes(16);
  const iv = crypto.randomBytes(12);
  let key: Buffer | null = null;
  let plaintext: Buffer | null = null;

  try {
    key = crypto.scryptSync(passphrase, salt, SCRYPT_KEY_LEN, {
      N: scryptN,
      r: SCRYPT_R,
      p: SCRYPT_P,
      maxmem: SCRYPT_MAXMEM,
    });
    const cipher = crypto.createCipheriv('aes-256-gcm', key, iv);
    cipher.setAAD(buildAeadAad(boundSettings));
    plaintext = Buffer.from(JSON.stringify(bundle), 'utf8');
    const ciphertext = Buffer.concat([cipher.update(plaintext), cipher.final()]);
    const tag = cipher.getAuthTag();

    return {
      kdf: 'scrypt',
      kdf_params: {
        N: scryptN,
        r: SCRYPT_R,
        p: SCRYPT_P,
        keyLen: SCRYPT_KEY_LEN,
      },
      cipher: 'aes-256-gcm',
      salt_b64: salt.toString('base64'),
      iv_b64: iv.toString('base64'),
      tag_b64: tag.toString('base64'),
      ciphertext_b64: ciphertext.toString('base64'),
    };
  } catch (err) {
    if (err instanceof SettingsTransferError) {
      throw err;
    }
    throw new SettingsTransferError('INVALID_FORMAT', '加密密钥封装失败，请稍后重试');
  } finally {
    if (plaintext) {
      plaintext.fill(0);
    }
    if (key) {
      key.fill(0);
    }
  }
}

function validateEncryptedSecretsEnvelope(raw: unknown): {
  envelope: EncryptedSecretsEnvelope;
  salt: Buffer;
  iv: Buffer;
  tag: Buffer;
  ciphertext: Buffer;
} {
  if (!isPlainRecord(raw)) {
    throw new SettingsTransferError('INVALID_FORMAT', '加密密钥区块缺失或格式损坏');
  }
  if (raw.kdf !== 'scrypt' || raw.cipher !== 'aes-256-gcm') {
    throw new SettingsTransferError('INVALID_FORMAT', '不支持的加密算法格式');
  }
  if (!isPlainRecord(raw.kdf_params)) {
    throw new SettingsTransferError('INVALID_FORMAT', '加密参数（kdf_params）缺失');
  }
  const N = raw.kdf_params.N;
  const r = raw.kdf_params.r;
  const p = raw.kdf_params.p;
  const keyLen = raw.kdf_params.keyLen;
  if (
    typeof N !== 'number' ||
    !ALLOWED_SCRYPT_N.has(N) ||
    r !== SCRYPT_R ||
    p !== SCRYPT_P ||
    keyLen !== SCRYPT_KEY_LEN
  ) {
    throw new SettingsTransferError('INVALID_FORMAT', '加密派生参数超出安全允许范围');
  }

  const salt = decodeStrictBase64(raw.salt_b64, 'encrypted_secrets.salt_b64');
  const iv = decodeStrictBase64(raw.iv_b64, 'encrypted_secrets.iv_b64');
  const tag = decodeStrictBase64(raw.tag_b64, 'encrypted_secrets.tag_b64');
  const ciphertext = decodeStrictBase64(raw.ciphertext_b64, 'encrypted_secrets.ciphertext_b64');

  if (
    salt.length < 16 ||
    salt.length > 64 ||
    iv.length !== 12 ||
    tag.length !== 16 ||
    ciphertext.length === 0
  ) {
    throw new SettingsTransferError('INVALID_FORMAT', '加密密钥数据长度无效或已截断');
  }

  return {
    envelope: {
      kdf: 'scrypt',
      kdf_params: { N, r, p, keyLen },
      cipher: 'aes-256-gcm',
      salt_b64: (raw.salt_b64 as string).trim(),
      iv_b64: (raw.iv_b64 as string).trim(),
      tag_b64: (raw.tag_b64 as string).trim(),
      ciphertext_b64: (raw.ciphertext_b64 as string).trim(),
    },
    salt,
    iv,
    tag,
    ciphertext,
  };
}

export function decryptSecretBundle(
  envelope: EncryptedSecretsEnvelope,
  passphrase: string,
  boundSettings?: PortableAppSettings,
): SecretBundle {
  if (typeof passphrase !== 'string' || passphrase.length === 0) {
    throw new SettingsTransferError('PASSPHRASE_REQUIRED', '请输入导出时设置的迁移口令');
  }

  const { envelope: validated, salt, iv, tag, ciphertext } =
    validateEncryptedSecretsEnvelope(envelope);

  let key: Buffer | null = null;
  let decrypted: Buffer | null = null;

  try {
    key = crypto.scryptSync(passphrase, salt, validated.kdf_params.keyLen, {
      N: validated.kdf_params.N,
      r: validated.kdf_params.r,
      p: validated.kdf_params.p,
      maxmem: SCRYPT_MAXMEM,
    });
    const decipher = crypto.createDecipheriv('aes-256-gcm', key, iv);
    decipher.setAAD(buildAeadAad(boundSettings));
    decipher.setAuthTag(tag);
    decrypted = Buffer.concat([decipher.update(ciphertext), decipher.final()]);
    const plainText = decrypted.toString('utf8');
    const parsed = JSON.parse(plainText) as unknown;
    const bundle = normalizeDecryptedSecretBundle(parsed);
    if (countSecretsInBundle(bundle) === 0) {
      throw new SettingsTransferError('INVALID_FORMAT', '加密密钥区块内未包含任何有效 API 密钥');
    }
    return bundle;
  } catch (err) {
    if (err instanceof SettingsTransferError) {
      throw err;
    }
    throw new SettingsTransferError(
      'INVALID_PASSPHRASE',
      '迁移口令不正确或配置文件已篡改/损坏，未修改当前设置',
    );
  } finally {
    if (decrypted) {
      decrypted.fill(0);
    }
    if (key) {
      key.fill(0);
    }
  }
}

export interface CreateExportDocumentParams {
  settings: unknown;
  uiPreferences: unknown;
  appVersion: string;
  includeSecrets: boolean;
  secretBundle?: SecretBundle;
  passphrase?: string;
  exportedAt?: string;
  scryptN?: number;
}

export function createExportDocument(params: CreateExportDocumentParams): {
  document: PortableSettingsDocument;
  includedSecrets: boolean;
  secretCount: number;
} {
  const settings = sanitizePortableSettings(params.settings);
  const uiPreferences = sanitizeUiPreferences(params.uiPreferences);
  const secretCount = params.secretBundle ? countSecretsInBundle(params.secretBundle) : 0;

  let encryptedSecrets: EncryptedSecretsEnvelope | undefined;
  let includedSecrets = false;

  if (params.includeSecrets && params.secretBundle && secretCount > 0) {
    encryptedSecrets = encryptSecretBundle(
      toPortableSecretBundle(params.secretBundle),
      params.passphrase ?? '',
      settings,
      params.scryptN ?? SCRYPT_N,
    );
    includedSecrets = true;
  }

  const document: PortableSettingsDocument = {
    schema: SETTINGS_BUNDLE_SCHEMA,
    version: SETTINGS_BUNDLE_VERSION,
    exported_at: params.exportedAt ?? new Date().toISOString(),
    app_version: params.appVersion || '1.0.0',
    includes_secrets: includedSecrets,
    settings,
    ui_preferences: uiPreferences,
    ...(encryptedSecrets ? { encrypted_secrets: encryptedSecrets } : {}),
  };

  return {
    document,
    includedSecrets,
    secretCount: includedSecrets ? secretCount : 0,
  };
}

export function parseSettingsBundleText(rawText: string): {
  document: PortableSettingsDocument;
  preview: SettingsImportPreview;
} {
  const byteSize = Buffer.byteLength(rawText, 'utf8');
  if (byteSize > MAX_SETTINGS_IMPORT_BYTES) {
    throw new SettingsTransferError('FILE_TOO_LARGE', '配置文件体积超过 2 MB 上限');
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(rawText);
  } catch {
    throw new SettingsTransferError('INVALID_FORMAT', '所选文件不是有效的 JSON 配置文件');
  }

  if (!isPlainRecord(parsed)) {
    throw new SettingsTransferError('INVALID_FORMAT', '配置文件顶层必须为 JSON 对象');
  }

  if (parsed.schema !== SETTINGS_BUNDLE_SCHEMA) {
    throw new SettingsTransferError(
      'INVALID_FORMAT',
      '无法识别该文件：不是有效的 Meeting Copilot 系统设置导出文件',
    );
  }

  if (parsed.version !== SETTINGS_BUNDLE_VERSION) {
    throw new SettingsTransferError(
      'INVALID_FORMAT',
      `不支持的配置文件版本（v${String(parsed.version)}），请使用新版客户端导入`,
    );
  }

  if (typeof parsed.includes_secrets !== 'boolean') {
    throw new SettingsTransferError('INVALID_FORMAT', '配置文件字段无效：includes_secrets 必须为布尔值');
  }

  const settings = sanitizePortableSettings(parsed.settings);
  const uiPreferences = sanitizeUiPreferences(parsed.ui_preferences);
  const includesSecrets = parsed.includes_secrets;

  let encryptedSecrets: EncryptedSecretsEnvelope | undefined;
  if (includesSecrets) {
    encryptedSecrets = validateEncryptedSecretsEnvelope(parsed.encrypted_secrets).envelope;
  }

  const appVersion =
    typeof parsed.app_version === 'string' && parsed.app_version.trim()
      ? parsed.app_version.trim()
      : '未知版本';
  const exportedAt =
    typeof parsed.exported_at === 'string' && parsed.exported_at.trim()
      ? parsed.exported_at.trim()
      : '';

  const primaryProfile =
    settings.llm.profiles.find((p) => p.id === settings.llm.primary_profile_id) ??
    settings.llm.profiles[0];

  const document: PortableSettingsDocument = {
    schema: SETTINGS_BUNDLE_SCHEMA,
    version: SETTINGS_BUNDLE_VERSION,
    exported_at: exportedAt,
    app_version: appVersion,
    includes_secrets: includesSecrets,
    settings,
    ui_preferences: uiPreferences,
    ...(encryptedSecrets ? { encrypted_secrets: encryptedSecrets } : {}),
  };

  const preview: SettingsImportPreview = {
    appVersion,
    exportedAt,
    includesSecrets,
    asrProvider: settings.asr.provider,
    asrEngine: settings.asr.engine,
    primaryLlmName: primaryProfile?.name ?? settings.llm.primary_profile_id,
    primaryLlmModel: primaryProfile?.model ?? '',
    llmProfileCount: settings.llm.profiles.length,
    embeddingProvider: settings.embedding.provider,
    embeddingModel: settings.embedding.model,
    verbosity: settings.explain.verbosity,
    theme: uiPreferences.theme,
  };

  return { document, preview };
}

export function buildDefaultExportFilename(now: Date = new Date()): string {
  const yyyy = String(now.getFullYear());
  const mm = String(now.getMonth() + 1).padStart(2, '0');
  const dd = String(now.getDate()).padStart(2, '0');
  return `meeting-copilot-settings-${yyyy}${mm}${dd}.mc-settings.json`;
}
