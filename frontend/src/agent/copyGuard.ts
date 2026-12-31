/**
 * Synchronous single-flight, single-use, 10s-TTL verbatim copy guard for Wave 32 (`M32-FE-002`).
 *
 * Strictly enforces `planning/ccr/CCR-040/HANDOFF_DRAFT_AND_MCP.md §2.1–2.2`:
 * - Zero Node imports, zero Electron/IPC calls, zero network calls, zero persistent browser storage.
 * - `normalizeVerbatimText` validates BEFORE UTF-8 encoding: rejects `\x00`, unsafe control
 *   characters, UTF-16 lone surrogates (`0xD800..0xDFFF`), and length > 16,384 chars;
 *   normalizes ONLY `\r\n` and `\r` -> `\n` while preserving ALL empty lines and whitespace.
 * - `CopyGuardController` uses a synchronous `inFlight` mutex BEFORE any `await` so double-clicking
 *   invokes `ClipboardWriter.writeText` at most ONCE.
 * - One-time permit (`expiresInMs <= 10_000`) is bound to exact `previewDigest` and `frozenText`,
 *   re-checked against 10-category sentinels prior to clipboard write, consumed on write attempt,
 *   and synchronously revoked across all 6 invalidation triggers.
 */

import {
  MAX_HANDOFF_TEXT_CHARS,
  scanHandoffSentinels,
  validateHandoffTextEncoding,
  type HandoffSentinelScanResult,
} from '../review/agent/handoffSanitizer';

export { MAX_HANDOFF_TEXT_CHARS };

export const HANDOFF_PERMIT_TTL_MS = 10_000;
const HEX32_RE = /^[a-f0-9]{32}$/;
const HEX64_RE = /^[a-f0-9]{64}$/;

export interface ClipboardWriter {
  writeText(text: string): Promise<void>;
}

export type CopyInvalidationReason =
  | 'return_to_edit'
  | 'text_edited'
  | 'window_or_tab_leave'
  | 'scope_or_version_changed'
  | 'permit_expired'
  | 'material_or_sentinel_blocked'
  | 'clipboard_error';

export interface CopyPermit {
  readonly receiptId: string;
  readonly previewDigest: string;
  readonly frozenText: string;
  readonly issuedAtMs: number;
  readonly expiresAtMs: number;
  readonly consumed: boolean;
  readonly revoked: boolean;
  readonly revokedReason?: CopyInvalidationReason;
}

export type CopyGuardFailureReason =
  | 'invalid_text'
  | 'sentinel_blocked'
  | 'in_flight'
  | 'no_permit'
  | 'permit_consumed'
  | 'permit_revoked'
  | 'permit_expired'
  | 'digest_mismatch'
  | 'text_mismatch'
  | 'clipboard_unavailable'
  | 'clipboard_failed';

export type CopyGuardResult =
  | {
      readonly ok: true;
      readonly receiptId: string;
      readonly previewDigest: string;
      readonly copiedText: string;
    }
  | {
      readonly ok: false;
      readonly reason: CopyGuardFailureReason;
      readonly message: string;
      readonly sentinelResult?: HandoffSentinelScanResult;
    };

export function createDefaultClipboardWriter(): ClipboardWriter | null {
  const nav = typeof globalThis !== 'undefined' ? globalThis.navigator : undefined;
  const clip = nav?.clipboard;
  if (!clip || typeof clip.writeText !== 'function') {
    return null;
  }
  return {
    writeText: (text: string) => clip.writeText(text),
  };
}

/**
 * Validates `\x00`, unsafe control characters, UTF-16 lone surrogates, and max length (`16,384`)
 * BEFORE normalizing `\r\n`/`\r` to `\n`, preserving every empty line and space verbatim.
 */
export function normalizeVerbatimText(
  raw: string,
): { ok: true; text: string } | { ok: false; reason: 'invalid_text'; message: string } {
  if (typeof raw !== 'string') {
    return { ok: false, reason: 'invalid_text', message: '交接文本必须为字符串，已阻止预览与复制。' };
  }
  const encoding = validateHandoffTextEncoding(raw);
  if (!encoding.ok) {
    const firstMsg =
      encoding.violations[0]?.message ?? '文本包含控制字符、孤立代理码元或超过 16,384 字符上限。';
    return { ok: false, reason: 'invalid_text', message: firstMsg };
  }
  const normalized = raw.replace(/\r\n|\r/g, '\n');
  if (normalized.length === 0 || normalized.trim().length === 0) {
    return { ok: false, reason: 'invalid_text', message: '交接文本为空，已阻止进入逐字预览。' };
  }
  return { ok: true, text: normalized };
}

const SHA256_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

function sha256BytesPure(data: Uint8Array): string {
  const bitLen = data.length * 8;
  const paddedLen = Math.ceil((data.length + 9) / 64) * 64;
  const buf = new Uint8Array(paddedLen);
  buf.set(data, 0);
  buf[data.length] = 0x80;
  const hiBits = Math.floor(bitLen / 0x100000000);
  const loBits = bitLen >>> 0;
  const view = new DataView(buf.buffer);
  view.setUint32(paddedLen - 8, hiBits, false);
  view.setUint32(paddedLen - 4, loBits, false);

  let h0 = 0x6a09e667;
  let h1 = 0xbb67ae85;
  let h2 = 0x3c6ef372;
  let h3 = 0xa54ff53a;
  let h4 = 0x510e527f;
  let h5 = 0x9b05688c;
  let h6 = 0x1f83d9ab;
  let h7 = 0x5be0cd19;
  const w = new Uint32Array(64);

  for (let offset = 0; offset < paddedLen; offset += 64) {
    for (let i = 0; i < 16; i += 1) {
      w[i] = view.getUint32(offset + i * 4, false);
    }
    for (let i = 16; i < 64; i += 1) {
      const s0 =
        ((w[i - 15]! >>> 7) | (w[i - 15]! << 25)) ^
        ((w[i - 15]! >>> 18) | (w[i - 15]! << 14)) ^
        (w[i - 15]! >>> 3);
      const s1 =
        ((w[i - 2]! >>> 17) | (w[i - 2]! << 15)) ^
        ((w[i - 2]! >>> 19) | (w[i - 2]! << 13)) ^
        (w[i - 2]! >>> 10);
      w[i] = (w[i - 16]! + s0 + w[i - 7]! + s1) >>> 0;
    }

    let a = h0;
    let b = h1;
    let c = h2;
    let d = h3;
    let e = h4;
    let f = h5;
    let g = h6;
    let h = h7;

    for (let i = 0; i < 64; i += 1) {
      const S1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
      const ch = (e & f) ^ (~e & g);
      const temp1 = (h + S1 + ch + SHA256_K[i]! + w[i]!) >>> 0;
      const S0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const temp2 = (S0 + maj) >>> 0;

      h = g;
      g = f;
      f = e;
      e = (d + temp1) >>> 0;
      d = c;
      c = b;
      b = a;
      a = (temp1 + temp2) >>> 0;
    }

    h0 = (h0 + a) >>> 0;
    h1 = (h1 + b) >>> 0;
    h2 = (h2 + c) >>> 0;
    h3 = (h3 + d) >>> 0;
    h4 = (h4 + e) >>> 0;
    h5 = (h5 + f) >>> 0;
    h6 = (h6 + g) >>> 0;
    h7 = (h7 + h) >>> 0;
  }

  return [h0, h1, h2, h3, h4, h5, h6, h7]
    .map((val) => val.toString(16).padStart(8, '0'))
    .join('');
}

export async function sha256HexUtf8(text: string): Promise<string> {
  // Canonical evidence JSON has its own source budgets, independent of the preview.
  const bytes = new TextEncoder().encode(text);
  const cryptoObj = globalThis.crypto;
  if (cryptoObj?.subtle) {
    const hashBuf = await cryptoObj.subtle.digest('SHA-256', bytes);
    const arr = new Uint8Array(hashBuf);
    let hex = '';
    for (let i = 0; i < arr.length; i += 1) {
      hex += arr[i]!.toString(16).padStart(2, '0');
    }
    return hex;
  }
  return sha256BytesPure(bytes);
}

/**
 * Computes 64-hex lowercase UTF-8 SHA-256 over normalized verbatim preview text.
 * Rejects `\x00`, lone UTF-16 surrogates, unnormalized `\r`, or length > `16,384`.
 */
export async function computePreviewDigest(normalizedText: string): Promise<string> {
  if (normalizedText.includes('\r')) {
    throw new Error('预览文本尚未完成换行规范化，拒绝计算摘要。');
  }
  const encoding = validateHandoffTextEncoding(normalizedText);
  if (!encoding.ok) {
    throw new Error(encoding.violations[0]?.message ?? '文本包含非法编码或超长字符');
  }
  return sha256HexUtf8(normalizedText);
}

export function defaultMonotonicClock(): number {
  const perf = typeof globalThis !== 'undefined' ? globalThis.performance : undefined;
  if (perf && typeof perf.now === 'function') {
    return perf.now();
  }
  return Date.now();
}

export class CopyGuardController {
  private readonly clock: () => number;
  private clipboardWriter: ClipboardWriter | null;
  private activePermit: CopyPermit | null = null;
  private inFlight = false;

  constructor(options?: {
    clock?: () => number;
    clipboardWriter?: ClipboardWriter | null;
  }) {
    this.clock = options?.clock ?? defaultMonotonicClock;
    this.clipboardWriter =
      options?.clipboardWriter !== undefined
        ? options.clipboardWriter
        : createDefaultClipboardWriter();
  }

  setClipboardWriter(writer: ClipboardWriter | null | undefined): void {
    this.clipboardWriter = writer !== undefined ? writer : createDefaultClipboardWriter();
  }

  getActivePermit(): CopyPermit | null {
    if (!this.activePermit) return null;
    if (!this.activePermit.revoked && !this.activePermit.consumed && this.clock() >= this.activePermit.expiresAtMs) {
      this.activePermit = {
        ...this.activePermit,
        revoked: true,
        revokedReason: 'permit_expired',
      };
    }
    return this.activePermit;
  }

  hasValidPermit(): boolean {
    const p = this.getActivePermit();
    return Boolean(p && !p.consumed && !p.revoked && this.clock() < p.expiresAtMs);
  }

  issuePermit(params: {
    receiptId: string;
    previewDigest: string;
    frozenText: string;
    ttlMs?: number;
    issuedAtMs?: number;
  }): CopyPermit {
    if (!HEX32_RE.test(params.receiptId)) {
      throw new Error('非法的复制许可编号格式。');
    }
    if (!HEX64_RE.test(params.previewDigest)) {
      throw new Error('非法的预览摘要格式。');
    }
    const enc = validateHandoffTextEncoding(params.frozenText);
    if (!enc.ok || params.frozenText.includes('\r')) {
      throw new Error('待授权的预览文本未通过编码或换行校验。');
    }
    const ttlMs = Math.max(1, Math.min(HANDOFF_PERMIT_TTL_MS, params.ttlMs ?? HANDOFF_PERMIT_TTL_MS));
    const issuedAtMs = params.issuedAtMs ?? this.clock();
    const permit: CopyPermit = {
      receiptId: params.receiptId,
      previewDigest: params.previewDigest,
      frozenText: params.frozenText,
      issuedAtMs,
      expiresAtMs: issuedAtMs + ttlMs,
      consumed: false,
      revoked: false,
    };
    this.activePermit = permit;
    return permit;
  }

  revoke(reason: CopyInvalidationReason): void {
    if (this.activePermit && !this.activePermit.revoked) {
      this.activePermit = {
        ...this.activePermit,
        revoked: true,
        revokedReason: reason,
      };
    }
  }

  clear(): void {
    this.activePermit = null;
  }

  /**
   * Executes at most ONE clipboard write per valid permit.
   * Sets `inFlight = true` synchronously BEFORE any `await` so rapid double-clicks
   * cannot issue concurrent writes.
   */
  async executeCopyOnce(options?: {
    expectedDigest?: string;
    expectedText?: string;
    extraNames?: readonly string[];
  }): Promise<CopyGuardResult> {
    if (this.inFlight) {
      return {
        ok: false,
        reason: 'in_flight',
        message: '正在写入本机剪贴板，请勿重复点击。',
      };
    }
    this.inFlight = true;
    try {
      const permit = this.activePermit;
      if (!permit) {
        return {
          ok: false,
          reason: 'no_permit',
          message: '当前没有有效的一次性复制许可，请先生成逐字预览并确认。',
        };
      }
      if (permit.consumed) {
        return {
          ok: false,
          reason: 'permit_consumed',
          message: '本次一次性复制许可已使用，请返回编辑或重新生成逐字预览。',
        };
      }
      if (permit.revoked && permit.revokedReason !== 'permit_expired') {
        return {
          ok: false,
          reason: 'permit_revoked',
          message: '旧复制许可已失效，请重新生成逐字预览后再复制。',
        };
      }
      const nowMs = this.clock();
      if (permit.revoked || nowMs >= permit.expiresAtMs) {
        this.activePermit = {
          ...permit,
          revoked: true,
          revokedReason: 'permit_expired',
        };
        return {
          ok: false,
          reason: 'permit_expired',
          message: '一次性复制许可已超过 10 秒有效期，请重新生成逐字预览。',
        };
      }
      if (options?.expectedDigest !== undefined && options.expectedDigest !== permit.previewDigest) {
        this.revoke('scope_or_version_changed');
        return {
          ok: false,
          reason: 'digest_mismatch',
          message: '预览摘要已变化，已废弃旧复制许可。',
        };
      }
      if (options?.expectedText !== undefined && options.expectedText !== permit.frozenText) {
        this.revoke('text_edited');
        return {
          ok: false,
          reason: 'text_mismatch',
          message: '交接文本与冻结预览不一致，已废弃旧复制许可。',
        };
      }

      const encoding = validateHandoffTextEncoding(permit.frozenText);
      if (!encoding.ok) {
        this.revoke('material_or_sentinel_blocked');
        return {
          ok: false,
          reason: 'invalid_text',
          message: encoding.violations[0]?.message ?? '文本包含非法编码或超长字符，已阻止复制。',
        };
      }
      const sentinelResult = scanHandoffSentinels(permit.frozenText, {
        extraNames: options?.extraNames,
      });
      if (!sentinelResult.clean) {
        this.revoke('material_or_sentinel_blocked');
        return {
          ok: false,
          reason: 'sentinel_blocked',
          message: sentinelResult.matches[0]?.message ?? '文本命中禁发哨兵规则，已阻止复制。',
          sentinelResult,
        };
      }

      const writer = this.clipboardWriter ?? createDefaultClipboardWriter();
      if (!writer || typeof writer.writeText !== 'function') {
        this.revoke('clipboard_error');
        return {
          ok: false,
          reason: 'clipboard_unavailable',
          message: '当前运行环境无法访问本机剪贴板，未写入任何内容，当前草稿仍保留，请重新预览或手动全选复制。',
        };
      }

      // Consume permit immediately prior to awaiting OS clipboard I/O so no concurrent attempt can pass.
      const consumedPermit: CopyPermit = {
        ...permit,
        consumed: true,
      };
      this.activePermit = consumedPermit;

      try {
        await writer.writeText(permit.frozenText);
      } catch {
        this.activePermit = {
          ...consumedPermit,
          revoked: true,
          revokedReason: 'clipboard_error',
        };
        return {
          ok: false,
          reason: 'clipboard_failed',
          message: '写入本机剪贴板失败，已清理旧许可；当前草稿仍完整保留，请重新生成逐字预览。',
        };
      }

      return {
        ok: true,
        receiptId: permit.receiptId,
        previewDigest: permit.previewDigest,
        copiedText: permit.frozenText,
      };
    } finally {
      this.inFlight = false;
    }
  }
}
