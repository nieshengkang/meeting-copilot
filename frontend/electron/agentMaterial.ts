/**
 * Controlled Electron main-process read-only local file proxy (Wave 31 / M31-DESK-001).
 *
 * All four `w31:material-*` IPC channel names live EXCLUSIVELY in this module so
 * ordinary, J4, W28-only, floating, and splash bundles carry zero `w31:material-` strings.
 *
 * Security invariants (`DESKTOP_MATERIAL_AND_CHECKS.md §1`):
 * - Main window ONLY (`acceptsMainWindow` verifies non-destroyed, exact `file:` main URL,
 *   mainFrame, non-floating, and focused except for `w31:material-revoke`).
 * - Zero directory scanning, zero child-process execution, zero network requests, zero writes.
 * - Zero path/dir/filePath inputs from renderer; single IPC JSON request <= 8,192 B.
 * - Hard quotas: <= 5 files, <= 256 KiB per file, <= 1 MiB total, whitelist `.ts/.tsx/.js/.py/.java`.
 * - 14-class rejection matrix + TOCTOU (`lstat`/`realpath`/`fstat` dev/ino/size/mtimeMs + UTF-8 SHA-256).
 */

import { createHash, randomBytes } from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import type { BrowserWindow, Dialog, IpcMain, IpcMainInvokeEvent, IpcRenderer, OpenDialogOptions } from 'electron';
import type {
  AgentMaterialAllowedExt,
  AgentMaterialAuthorizedFile,
  AgentMaterialAuthorizeResult,
  AgentMaterialBridge,
  AgentMaterialCategory,
  AgentMaterialErrorCode,
  AgentMaterialMatchEntry,
  AgentMaterialMatchedFile,
  AgentMaterialMatchResult,
  AgentMaterialPickPreviewFile,
  AgentMaterialPickResult,
  AgentMaterialRejectedEntry,
  AgentMaterialRejectReasonCode,
  AgentMaterialRevokeResult,
} from './types';

export const MATERIAL_IPC_CHANNELS = {
  PICK: 'w31:material-pick',
  AUTHORIZE: 'w31:material-authorize',
  MATCH: 'w31:material-match',
  REVOKE: 'w31:material-revoke',
} as const;

export const MATERIAL_MAX_PAYLOAD_BYTES = 8_192;
export const MATERIAL_MAX_FILES = 5;
export const MATERIAL_MAX_FILE_BYTES = 262_144; // 256 KiB
export const MATERIAL_MAX_TOTAL_BYTES = 1_048_576; // 1 MiB
export const MATERIAL_PICK_TTL_MS = 60_000;
export const MATERIAL_MAX_MATCHES_PER_FILE = 3;
export const MATERIAL_CONTEXT_LINES = 3;
export const MATERIAL_MAX_SNIPPET_CHARS = 1_200;

/**
 * Honest pure-Node.js / zero-subprocess / zero-native-addon residual limits
 * documented in `DESKTOP_MATERIAL_AND_CHECKS.md §1.3` (Rule 6 & Rule 7).
 */
export const MATERIAL_RESIDUAL_LIMITS = {
  DRIVE_FIXED: 'RESIDUAL_LIMIT / NOT_ENFORCED_WITHOUT_NATIVE_API',
  FILE_ATTRIBUTE_HIDDEN: 'RESIDUAL_LIMIT / NOT_ENFORCED_WITHOUT_NATIVE_API',
} as const;

export const MATERIAL_ALLOWED_EXTENSIONS = new Set<AgentMaterialAllowedExt>([
  '.ts',
  '.tsx',
  '.js',
  '.py',
  '.java',
]);

const VALID_CATEGORIES = new Set<AgentMaterialCategory>([
  'timeout_constant',
  'payment_status_query',
  'inventory_release',
]);

const HEX32_RE = /^[a-f0-9]{32}$/;
const HEX64_RE = /^[a-f0-9]{64}$/;
const CONTROL_CHAR_RE = /[\u0000-\u001f\u007f]/;
const WIN_DRIVE_LOCAL_RE = /^[A-Za-z]:\\/;
const RESERVED_DEVICE_NAME_RE = /^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$/i;
const SENSITIVE_NAME_TOKEN_RE = /(?:secret|token|password|credential)/i;
const SENSITIVE_KEY_PREFIX_RE = /^(?:id_rsa|id_dsa|id_ecdsa|id_ed25519)/i;
const SENSITIVE_DOUBLE_EXT_RE = /\.(?:pem|key|env|p12|pfx|crt|cer|jks|keystore)(?:\.|$)/i;
const SENSITIVE_CONTENT_PATTERNS: readonly RegExp[] = [
  /-----BEGIN/,
  /(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{16,}/,
  /(?<![A-Za-z0-9])sk-proj-[A-Za-z0-9_-]{16,}/,
];

const POSIX_FORBIDDEN_PREFIXES = ['/etc/', '/var/', '/proc/', '/dev/', '/sys/'];
const MAX_REVOKED_HISTORY = 512;

const CATEGORY_PATTERNS: Record<AgentMaterialCategory, RegExp> = {
  timeout_constant:
    /\b[A-Za-z_][A-Za-z0-9_]*(?:timeout|expire|expiration|ttl|deadline|unpaid_?(?:min|sec|ms|duration)|close_?(?:order_?)?(?:after|delay|timeout|min|sec))[A-Za-z0-9_]*\b|\b(?:timeout|expire|expiration|ttl|deadline|unpaid_?(?:min|sec|ms|duration)|close_?(?:order_?)?(?:after|delay|timeout|min|sec))[A-Za-z0-9_]*\b|(?:超时(?:关闭|期限|时间|分钟|阈值)|付款期限|订单有效期|过期时间|到期关闭)/gi,
  payment_status_query:
    /\b(?:(?:query|check|fetch|get|verify|lookup|poll|confirm)_?(?:pay(?:ment)?_?(?:status|state|result)|paid)|pay(?:ment)?_?(?:status|state)(?:_?(?:query|check|lookup))?|is_?(?:order_)?paid|has_?paid)\b|(?:查询支付(?:状态|结果)|支付状态查询|先查支付|确认是否已付款)/gi,
  inventory_release:
    /\b(?:(?:release|restore|unlock|return|rollback|revert|free)_?(?:inventory|stock)|(?:inventory|stock)_?(?:release|restore|unlock|rollback|revert))\b|(?:释放库存|库存释放|回滚库存|解锁库存)/gi,
};

export interface MaterialStatLike {
  isFile(): boolean;
  isDirectory(): boolean;
  isSymbolicLink(): boolean;
  dev: number;
  ino: number;
  size: number;
  mtimeMs: number;
}

export interface MaterialFsOps {
  lstatSync(filePath: string): MaterialStatLike;
  realpathSyncNative(filePath: string): string;
  openSync(filePath: string, flags: number): number;
  fstatSync(fd: number): MaterialStatLike;
  readSync(fd: number, buffer: Buffer, offset: number, length: number, position: number | null): number;
  closeSync(fd: number): void;
  readonly O_RDONLY: number;
}

function createDefaultFsOps(): MaterialFsOps {
  return {
    lstatSync: (p) => fs.lstatSync(p),
    realpathSyncNative: (p) => fs.realpathSync.native(p),
    openSync: (p, flags) => fs.openSync(p, flags),
    fstatSync: (fd) => fs.fstatSync(fd),
    readSync: (fd, buf, off, len, pos) => fs.readSync(fd, buf, off, len, pos),
    closeSync: (fd) => fs.closeSync(fd),
    O_RDONLY: fs.constants.O_RDONLY,
  };
}

export interface MaterialWindowLike {
  isDestroyed(): boolean;
  isFocused(): boolean;
  webContents: {
    getURL(): string;
    mainFrame: { url: string };
  };
}

export interface MaterialEventLike {
  sender: unknown;
  senderFrame: { url: string } | null;
}

export interface AgentMaterialHostOptions {
  getMainWindow: () => MaterialWindowLike | null;
  distIndexUrl: string;
  showOpenDialog?: (
    win: MaterialWindowLike,
    options: OpenDialogOptions,
  ) => Promise<{ canceled: boolean; filePaths: string[] }>;
  fsOps?: Partial<MaterialFsOps>;
  platform?: NodeJS.Platform;
  now?: () => number;
  pickTtlMs?: number;
}

interface FileIdentity {
  fullPath: string;
  displayName: string;
  ext: AgentMaterialAllowedExt;
  dev: number;
  ino: number;
  size: number;
  mtimeMs: number;
}

interface PendingPickState {
  pickToken: string;
  scopeSnapshot: string;
  expiresAt: number;
  mainGen: number;
  entriesByPreviewId: Map<string, FileIdentity>;
}

interface AuthorizedFileRecord extends FileIdentity {
  materialRef: string;
  lineCount: number;
  contentSha256: string;
}

interface ActiveGrantState {
  grantId: string;
  scopeSnapshot: string;
  mainGen: number;
  files: AuthorizedFileRecord[];
}

type PathCheckOutcome =
  | {
      ok: true;
      identity: FileIdentity;
      text?: string;
      lines?: string[];
      contentSha256?: string;
      byteLength?: number;
    }
  | { ok: false; reasonCode: AgentMaterialRejectReasonCode };

type CharZone = 'code' | 'comment' | 'string';

function isPlainObject(value: unknown): value is Record<string, unknown> {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return false;
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

function hasExactKeys(obj: Record<string, unknown>, keys: readonly string[]): boolean {
  const actual = Object.keys(obj);
  if (actual.length !== keys.length) return false;
  return keys.every((k) => Object.prototype.hasOwnProperty.call(obj, k));
}

function withinByteLimit(value: unknown): boolean {
  try {
    const serialized = JSON.stringify(value);
    if (typeof serialized !== 'string') return false;
    return Buffer.byteLength(serialized, 'utf8') <= MATERIAL_MAX_PAYLOAD_BYTES;
  } catch {
    return false;
  }
}

function randomHex16(): string {
  return randomBytes(16).toString('hex');
}

function addBounded(set: Set<string>, value: string, max = MAX_REVOKED_HISTORY): void {
  if (set.has(value)) {
    set.delete(value);
  }
  while (set.size >= max) {
    const oldest = set.values().next().value;
    if (oldest === undefined) break;
    set.delete(oldest);
  }
  set.add(value);
}

function truncateUtf16(text: string, maxChars: number): string {
  if (text.length <= maxChars) return text;
  let end = maxChars;
  const last = text.charCodeAt(end - 1);
  if (last >= 0xd800 && last <= 0xdbff) {
    end -= 1;
  }
  return text.slice(0, end);
}

function hasSensitiveContent(text: string): boolean {
  return SENSITIVE_CONTENT_PATTERNS.some((re) => re.test(text));
}

function validateFileNameSafety(baseName: string, ext: string): AgentMaterialRejectReasonCode | null {
  const lower = baseName.toLowerCase();
  if (
    SENSITIVE_NAME_TOKEN_RE.test(lower) ||
    SENSITIVE_KEY_PREFIX_RE.test(lower) ||
    SENSITIVE_DOUBLE_EXT_RE.test(lower)
  ) {
    return 'sensitive_file';
  }
  if (!MATERIAL_ALLOWED_EXTENSIONS.has(ext as AgentMaterialAllowedExt)) {
    return 'disallowed_extension';
  }
  return null;
}

function validateSyntaxPath(
  rawPath: unknown,
  platform: NodeJS.Platform,
): { ok: true; resolved: string; displayName: string; ext: string } | { ok: false; reasonCode: AgentMaterialRejectReasonCode } {
  if (typeof rawPath !== 'string' || rawPath.length === 0 || rawPath.length > 4096) {
    return { ok: false, reasonCode: 'non_local_path' };
  }
  if (CONTROL_CHAR_RE.test(rawPath)) {
    return { ok: false, reasonCode: 'non_local_path' };
  }
  if (/^file:/i.test(rawPath)) {
    return { ok: false, reasonCode: 'non_local_path' };
  }
  if (/^\\\\[.?][\\/]/.test(rawPath) || /^\/\/[.?]\//.test(rawPath)) {
    return { ok: false, reasonCode: 'device_path' };
  }
  if (rawPath.startsWith('\\\\') || rawPath.startsWith('//')) {
    return { ok: false, reasonCode: 'unc_or_network_path' };
  }

  const pathMod = platform === 'win32' ? path.win32 : path.posix;
  let segments: string[];

  if (platform === 'win32') {
    if (!WIN_DRIVE_LOCAL_RE.test(rawPath)) {
      return { ok: false, reasonCode: 'non_local_path' };
    }
    if (rawPath.slice(2).includes(':')) {
      return { ok: false, reasonCode: 'ntfs_ads' };
    }
    if (rawPath.includes('/')) {
      return { ok: false, reasonCode: 'non_local_path' };
    }
    if (rawPath.slice(3) === '') {
      return { ok: false, reasonCode: 'directory' };
    }
    segments = rawPath.slice(3).split('\\');
  } else {
    if (rawPath.includes(':')) {
      return { ok: false, reasonCode: 'ntfs_ads' };
    }
    if (!pathMod.isAbsolute(rawPath)) {
      return { ok: false, reasonCode: 'non_local_path' };
    }
    if (POSIX_FORBIDDEN_PREFIXES.some((prefix) => rawPath.startsWith(prefix))) {
      return { ok: false, reasonCode: 'non_local_path' };
    }
    if (rawPath === '/') {
      return { ok: false, reasonCode: 'directory' };
    }
    segments = rawPath.slice(1).split('/');
  }

  if (segments.length === 0) {
    return { ok: false, reasonCode: 'directory' };
  }
  for (const seg of segments) {
    if (seg === '' || seg === '.' || seg === '..') {
      return { ok: false, reasonCode: 'path_alias_or_short_name' };
    }
    if (platform === 'win32' && /[. ]$/.test(seg)) {
      return { ok: false, reasonCode: 'reserved_device_name' };
    }
    if (seg.startsWith('.')) {
      return { ok: false, reasonCode: 'hidden_path' };
    }
    const baseWithoutExt = seg.replace(/[. ]+$/, '').split('.')[0] ?? '';
    if (RESERVED_DEVICE_NAME_RE.test(baseWithoutExt)) {
      return { ok: false, reasonCode: 'reserved_device_name' };
    }
  }

  const resolved = pathMod.resolve(rawPath);
  const sameInput =
    platform === 'win32' ? resolved.toLowerCase() === rawPath.toLowerCase() : resolved === rawPath;
  if (!sameInput) {
    return { ok: false, reasonCode: 'path_alias_or_short_name' };
  }

  const displayName = pathMod.basename(resolved);
  const ext = pathMod.extname(displayName).toLowerCase();

  return {
    ok: true,
    resolved,
    displayName,
    ext,
  };
}

function readFdBounded(
  fsOps: MaterialFsOps,
  fd: number,
  maxBytes: number,
): { ok: true; buf: Buffer } | { ok: false; reasonCode: AgentMaterialRejectReasonCode } {
  const chunks: Buffer[] = [];
  let total = 0;
  const chunkSize = 16_384;
  while (true) {
    const remainingCap = maxBytes + 1 - total;
    const toRead = Math.min(chunkSize, remainingCap);
    if (toRead <= 0) {
      return { ok: false, reasonCode: 'file_too_large' };
    }
    const scratch = Buffer.allocUnsafe(toRead);
    const bytesRead = fsOps.readSync(fd, scratch, 0, toRead, null);
    if (bytesRead <= 0) break;
    total += bytesRead;
    if (total > maxBytes) {
      return { ok: false, reasonCode: 'file_too_large' };
    }
    chunks.push(bytesRead === toRead ? scratch : scratch.subarray(0, bytesRead));
  }
  return { ok: true, buf: chunks.length === 1 ? chunks[0] : Buffer.concat(chunks, total) };
}

function inspectFile(
  rawPath: unknown,
  fsOps: MaterialFsOps,
  platform: NodeJS.Platform,
  readContent: boolean,
): PathCheckOutcome {
  const syntax = validateSyntaxPath(rawPath, platform);
  if (!syntax.ok) {
    return syntax;
  }

  const pathMod = platform === 'win32' ? path.win32 : path.posix;
  const { resolved, displayName, ext } = syntax;

  let leafLstat: MaterialStatLike | null = null;
  try {
    for (let cur = resolved; cur !== pathMod.dirname(cur); cur = pathMod.dirname(cur)) {
      const st = fsOps.lstatSync(cur);
      if (st.isSymbolicLink()) {
        return { ok: false, reasonCode: 'symlink_or_reparse' };
      }
      if (cur === resolved) {
        if (st.isDirectory()) return { ok: false, reasonCode: 'directory' };
        if (!st.isFile()) return { ok: false, reasonCode: 'not_regular_file' };
        leafLstat = st;
      } else if (!st.isDirectory()) {
        return { ok: false, reasonCode: 'not_regular_file' };
      }
    }
  } catch {
    const nameFailure = validateFileNameSafety(displayName, ext);
    if (nameFailure) {
      return { ok: false, reasonCode: nameFailure };
    }
    return { ok: false, reasonCode: 'unreadable_or_missing' };
  }

  const nameFailure = validateFileNameSafety(displayName, ext);
  if (nameFailure) {
    return { ok: false, reasonCode: nameFailure };
  }

  if (!leafLstat) {
    return { ok: false, reasonCode: 'unreadable_or_missing' };
  }

  let real: string;
  try {
    real = fsOps.realpathSyncNative(resolved);
  } catch {
    return { ok: false, reasonCode: 'unreadable_or_missing' };
  }

  const realSyntax = validateSyntaxPath(real, platform);
  if (!realSyntax.ok) {
    return realSyntax;
  }
  const realNameFailure = validateFileNameSafety(realSyntax.displayName, realSyntax.ext);
  if (realNameFailure) {
    return { ok: false, reasonCode: realNameFailure };
  }
  const sameReal =
    platform === 'win32' ? real.toLowerCase() === resolved.toLowerCase() : real === resolved;
  if (!sameReal) {
    return { ok: false, reasonCode: 'path_alias_or_short_name' };
  }

  let fd: number;
  try {
    fd = fsOps.openSync(real, fsOps.O_RDONLY);
  } catch {
    return { ok: false, reasonCode: 'unreadable_or_missing' };
  }

  try {
    const fst = fsOps.fstatSync(fd);
    if (fst.isDirectory()) {
      return { ok: false, reasonCode: 'directory' };
    }
    if (!fst.isFile() || fst.isSymbolicLink()) {
      return { ok: false, reasonCode: 'not_regular_file' };
    }
    if (fst.dev !== leafLstat.dev || fst.ino !== leafLstat.ino) {
      return { ok: false, reasonCode: 'symlink_or_reparse' };
    }
    if (!Number.isFinite(fst.size) || fst.size < 0 || fst.size > MATERIAL_MAX_FILE_BYTES) {
      return { ok: false, reasonCode: 'file_too_large' };
    }

    const identity: FileIdentity = {
      fullPath: real,
      displayName,
      ext: ext as AgentMaterialAllowedExt,
      dev: fst.dev,
      ino: fst.ino,
      size: fst.size,
      mtimeMs: fst.mtimeMs,
    };

    if (!readContent) {
      return { ok: true, identity };
    }

    const readRes = readFdBounded(fsOps, fd, MATERIAL_MAX_FILE_BYTES);
    if (!readRes.ok) {
      return readRes;
    }
    const { buf } = readRes;
    if (buf.includes(0)) {
      return { ok: false, reasonCode: 'binary_or_invalid_utf8' };
    }

    let text: string;
    try {
      text = new TextDecoder('utf-8', { fatal: true }).decode(buf);
    } catch {
      return { ok: false, reasonCode: 'binary_or_invalid_utf8' };
    }

    if (hasSensitiveContent(text)) {
      return { ok: false, reasonCode: 'sensitive_content' };
    }

    const contentSha256 = createHash('sha256').update(buf).digest('hex');
    const lines = text.length === 0 ? [''] : text.split(/\r?\n/);
    return {
      ok: true,
      identity,
      text,
      lines,
      contentSha256,
      byteLength: buf.length,
    };
  } catch {
    return { ok: false, reasonCode: 'unreadable_or_missing' };
  } finally {
    try {
      fsOps.closeSync(fd);
    } catch {
      // ignore close errors on already-closing fd
    }
  }
}

/**
 * Classifies every UTF-16 code unit in `source` as `'code'`, `'comment'`, or `'string'`
 * for `.ts`, `.tsx`, `.js`, `.py`, and `.java` so matches inside comments/strings can be
 * flagged deterministically without executing or evaluating source code.
 */
function classifyCharZones(source: string, ext: AgentMaterialAllowedExt): CharZone[] {
  const n = source.length;
  const zones = new Array<CharZone>(n).fill('code');
  const isPython = ext === '.py';

  let i = 0;
  type State =
    | { kind: 'code'; braceDepth?: number }
    | { kind: 'line_comment' }
    | { kind: 'block_comment' }
    | { kind: 'single' }
    | { kind: 'double' }
    | { kind: 'triple_single' }
    | { kind: 'triple_double' }
    | { kind: 'template' };

  let state: State = { kind: 'code' };
  const templateBraceStack: number[] = [];

  while (i < n) {
    const ch = source[i];
    const next = i + 1 < n ? source[i + 1] : '';
    const next2 = i + 2 < n ? source[i + 2] : '';

    if (state.kind === 'code') {
      if (isPython) {
        if (ch === '#') {
          zones[i] = 'comment';
          state = { kind: 'line_comment' };
          i += 1;
          continue;
        }
        if (ch === "'" && next === "'" && next2 === "'") {
          zones[i] = zones[i + 1] = zones[i + 2] = 'string';
          state = { kind: 'triple_single' };
          i += 3;
          continue;
        }
        if (ch === '"' && next === '"' && next2 === '"') {
          zones[i] = zones[i + 1] = zones[i + 2] = 'string';
          state = { kind: 'triple_double' };
          i += 3;
          continue;
        }
      } else {
        if (ch === '/' && next === '/') {
          zones[i] = zones[i + 1] = 'comment';
          state = { kind: 'line_comment' };
          i += 2;
          continue;
        }
        if (ch === '/' && next === '*') {
          zones[i] = zones[i + 1] = 'comment';
          state = { kind: 'block_comment' };
          i += 2;
          continue;
        }
        if (ch === '`') {
          zones[i] = 'string';
          state = { kind: 'template' };
          i += 1;
          continue;
        }
        if (templateBraceStack.length > 0) {
          if (ch === '{') {
            templateBraceStack[templateBraceStack.length - 1] += 1;
          } else if (ch === '}') {
            const top = templateBraceStack[templateBraceStack.length - 1] - 1;
            if (top <= 0) {
              templateBraceStack.pop();
              zones[i] = 'string';
              state = { kind: 'template' };
              i += 1;
              continue;
            }
            templateBraceStack[templateBraceStack.length - 1] = top;
          }
        }
      }

      if (ch === "'") {
        zones[i] = 'string';
        state = { kind: 'single' };
        i += 1;
        continue;
      }
      if (ch === '"') {
        zones[i] = 'string';
        state = { kind: 'double' };
        i += 1;
        continue;
      }

      zones[i] = 'code';
      i += 1;
      continue;
    }

    if (state.kind === 'line_comment') {
      if (ch === '\n') {
        zones[i] = 'code';
        state = { kind: 'code' };
      } else {
        zones[i] = 'comment';
      }
      i += 1;
      continue;
    }

    if (state.kind === 'block_comment') {
      if (ch === '*' && next === '/') {
        zones[i] = zones[i + 1] = 'comment';
        state = { kind: 'code' };
        i += 2;
      } else {
        zones[i] = 'comment';
        i += 1;
      }
      continue;
    }

    if (state.kind === 'triple_single' || state.kind === 'triple_double') {
      const q = state.kind === 'triple_single' ? "'" : '"';
      if (ch === '\\' && i + 1 < n) {
        zones[i] = zones[i + 1] = 'string';
        i += 2;
      } else if (ch === q && next === q && next2 === q) {
        zones[i] = zones[i + 1] = zones[i + 2] = 'string';
        state = { kind: 'code' };
        i += 3;
      } else {
        zones[i] = 'string';
        i += 1;
      }
      continue;
    }

    if (state.kind === 'template') {
      if (ch === '\\' && i + 1 < n) {
        zones[i] = zones[i + 1] = 'string';
        i += 2;
      } else if (ch === '$' && next === '{') {
        zones[i] = zones[i + 1] = 'string';
        templateBraceStack.push(1);
        state = { kind: 'code' };
        i += 2;
      } else if (ch === '`') {
        zones[i] = 'string';
        state = { kind: 'code' };
        i += 1;
      } else {
        zones[i] = 'string';
        i += 1;
      }
      continue;
    }

    // single | double string
    const quote = state.kind === 'single' ? "'" : '"';
    if (ch === '\\' && i + 1 < n) {
      zones[i] = zones[i + 1] = 'string';
      i += 2;
    } else if (ch === quote || ch === '\n') {
      zones[i] = ch === '\n' ? 'code' : 'string';
      state = { kind: 'code' };
      i += 1;
    } else {
      zones[i] = 'string';
      i += 1;
    }
  }

  return zones;
}

function splitLinesWithOffsets(source: string): Array<{ text: string; startOffset: number }> {
  const result: Array<{ text: string; startOffset: number }> = [];
  if (source.length === 0) {
    return [{ text: '', startOffset: 0 }];
  }
  const lineBreakRe = /\r?\n/g;
  let lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = lineBreakRe.exec(source)) !== null) {
    result.push({
      text: source.slice(lastIndex, m.index),
      startOffset: lastIndex,
    });
    lastIndex = m.index + m[0].length;
  }
  result.push({
    text: source.slice(lastIndex),
    startOffset: lastIndex,
  });
  return result;
}

function matchFileCategories(
  source: string,
  ext: AgentMaterialAllowedExt,
  categories: readonly AgentMaterialCategory[],
): AgentMaterialMatchEntry[] {
  const zones = classifyCharZones(source, ext);
  const lineEntries = splitLinesWithOffsets(source);
  const totalLines = lineEntries.length;

  type Candidate = AgentMaterialMatchEntry & { categoryOrder: number };
  const candidatesByCat = new Map<AgentMaterialCategory, Candidate[]>();
  for (const cat of categories) {
    candidatesByCat.set(cat, []);
  }

  categories.forEach((category, categoryOrder) => {
    const pattern = CATEGORY_PATTERNS[category];
    const bucket = candidatesByCat.get(category)!;

    for (let lineIdx = 0; lineIdx < lineEntries.length; lineIdx += 1) {
      const { text: lineText, startOffset } = lineEntries[lineIdx];
      pattern.lastIndex = 0;
      let hasCodeMatch = false;
      let hasNonCodeMatch = false;
      let m: RegExpExecArray | null;

      while ((m = pattern.exec(lineText)) !== null) {
        if (m[0].length === 0) {
          pattern.lastIndex += 1;
          continue;
        }
        const matchStart = startOffset + m.index;
        const matchEnd = matchStart + m[0].length;
        let allCode = true;
        for (let pos = matchStart; pos < matchEnd; pos += 1) {
          if (zones[pos] !== 'code') {
            allCode = false;
            break;
          }
        }
        if (allCode) {
          hasCodeMatch = true;
        } else {
          hasNonCodeMatch = true;
        }
      }

      if (!hasCodeMatch && !hasNonCodeMatch) {
        continue;
      }

      const lineNumber = lineIdx + 1;
      const startLine = Math.max(1, lineNumber - MATERIAL_CONTEXT_LINES);
      const endLine = Math.min(totalLines, lineNumber + MATERIAL_CONTEXT_LINES);
      const rawSnippet = lineEntries
        .slice(startLine - 1, endLine)
        .map((item) => item.text)
        .join('\n');

      bucket.push({
        category,
        lineNumber,
        startLine,
        endLine,
        snippet: truncateUtf16(rawSnippet, MATERIAL_MAX_SNIPPET_CHARS),
        inCommentOrString: !hasCodeMatch,
        categoryOrder,
      });
    }

    // Prefer real code hits before comment/string-only hints within each category
    bucket.sort((a, b) => {
      if (a.inCommentOrString !== b.inCommentOrString) {
        return a.inCommentOrString ? 1 : -1;
      }
      return a.lineNumber - b.lineNumber;
    });
  });

  // Round-robin across requested categories so up to 3 matches cover distinct categories first
  const selected: Candidate[] = [];
  const seenKey = new Set<string>();
  const indices = categories.map(() => 0);

  while (selected.length < MATERIAL_MAX_MATCHES_PER_FILE) {
    let progressed = false;
    for (let c = 0; c < categories.length; c += 1) {
      if (selected.length >= MATERIAL_MAX_MATCHES_PER_FILE) break;
      const bucket = candidatesByCat.get(categories[c])!;
      while (indices[c] < bucket.length) {
        const cand = bucket[indices[c]];
        indices[c] += 1;
        const key = `${cand.category}:${cand.lineNumber}`;
        if (!seenKey.has(key)) {
          seenKey.add(key);
          selected.push(cand);
          progressed = true;
          break;
        }
      }
    }
    if (!progressed) break;
  }

  selected.sort((a, b) => {
    if (a.lineNumber !== b.lineNumber) return a.lineNumber - b.lineNumber;
    return a.categoryOrder - b.categoryOrder;
  });

  return selected.map(({ category, lineNumber, startLine, endLine, snippet, inCommentOrString }) => ({
    category,
    lineNumber,
    startLine,
    endLine,
    snippet,
    inCommentOrString,
  }));
}

function fail(code: AgentMaterialErrorCode): { ok: false; code: AgentMaterialErrorCode } {
  return { ok: false, code };
}

export class AgentMaterialHost {
  private readonly getMainWindow: () => MaterialWindowLike | null;
  private readonly mainUrl: string;
  private readonly showOpenDialog: (
    win: MaterialWindowLike,
    options: OpenDialogOptions,
  ) => Promise<{ canceled: boolean; filePaths: string[] }>;
  private readonly fsOps: MaterialFsOps;
  private readonly platform: NodeJS.Platform;
  private readonly now: () => number;
  private readonly pickTtlMs: number;

  private mainGen = 0;
  private pickInFlight = false;
  private pendingPicks = new Map<string, PendingPickState>();
  private activeGrant: ActiveGrantState | null = null;
  private revokedPickTokens = new Set<string>();
  private revokedGrantIds = new Set<string>();
  private staleGrantIds = new Set<string>();

  constructor(options: AgentMaterialHostOptions) {
    this.getMainWindow = options.getMainWindow;
    this.mainUrl = options.distIndexUrl;
    this.showOpenDialog =
      options.showOpenDialog ??
      (async () => ({ canceled: true, filePaths: [] }));
    this.fsOps = { ...createDefaultFsOps(), ...options.fsOps };
    this.platform = options.platform ?? process.platform;
    this.now = options.now ?? (() => Date.now());
    this.pickTtlMs = Math.min(options.pickTtlMs ?? MATERIAL_PICK_TTL_MS, MATERIAL_PICK_TTL_MS);
  }

  acceptsMainWindow(
    event: MaterialEventLike,
    win: MaterialWindowLike | null,
    requireFocused: boolean,
  ): win is MaterialWindowLike {
    if (!win || win.isDestroyed()) return false;
    if (requireFocused && !win.isFocused()) return false;
    if (event.sender !== win.webContents) return false;
    if (!event.senderFrame || event.senderFrame !== win.webContents.mainFrame) return false;
    if (event.senderFrame.url !== this.mainUrl) return false;
    if (win.webContents.getURL() !== this.mainUrl) return false;
    return true;
  }

  revokeAll(): void {
    this.mainGen += 1;
    if (this.activeGrant) {
      addBounded(this.revokedGrantIds, this.activeGrant.grantId);
      this.activeGrant.files.length = 0;
      this.activeGrant = null;
    }
    for (const token of this.pendingPicks.keys()) {
      addBounded(this.revokedPickTokens, token);
    }
    this.pendingPicks.clear();
  }

  async pick(event: MaterialEventLike, input: unknown): Promise<AgentMaterialPickResult> {
    const mainWin = this.getMainWindow();
    if (!this.acceptsMainWindow(event, mainWin, true)) {
      return fail('invalid');
    }
    if (
      !withinByteLimit(input) ||
      !isPlainObject(input) ||
      !hasExactKeys(input, ['scopeSnapshot', 'purpose'])
    ) {
      return fail('invalid');
    }
    const { scopeSnapshot, purpose } = input;
    if (
      typeof scopeSnapshot !== 'string' ||
      !HEX64_RE.test(scopeSnapshot) ||
      purpose !== 'impact_check'
    ) {
      return fail('invalid');
    }
    if (this.pickInFlight) {
      return fail('unavailable');
    }

    const genAtStart = this.mainGen;
    this.pickInFlight = true;
    let dialogResult: { canceled: boolean; filePaths: string[] };
    try {
      dialogResult = await this.showOpenDialog(mainWin, {
        title: '选择代码文件（仅本机只读分析）',
        properties: ['openFile', 'multiSelections', 'dontAddToRecent'],
        filters: [
          {
            name: '受支持的源码文件 (*.ts, *.tsx, *.js, *.py, *.java)',
            extensions: ['ts', 'tsx', 'js', 'py', 'java'],
          },
        ],
      });
    } catch {
      return fail('unavailable');
    } finally {
      this.pickInFlight = false;
    }

    if (genAtStart !== this.mainGen) {
      return fail('revoked');
    }
    const currentWin = this.getMainWindow();
    if (!this.acceptsMainWindow(event, currentWin, false)) {
      return fail('invalid');
    }
    if (
      !dialogResult ||
      dialogResult.canceled ||
      !Array.isArray(dialogResult.filePaths) ||
      dialogResult.filePaths.length === 0
    ) {
      return fail('cancelled');
    }

    const pickToken = randomHex16();
    const rejected: AgentMaterialRejectedEntry[] = [];
    const entriesByPreviewId = new Map<string, FileIdentity>();
    const files: AgentMaterialPickPreviewFile[] = [];

    if (dialogResult.filePaths.length > MATERIAL_MAX_FILES) {
      rejected.push({ reasonCode: 'too_many_files' });
      this.storePendingPick(pickToken, scopeSnapshot, genAtStart, entriesByPreviewId);
      return {
        ok: true,
        pickToken,
        expiresInMs: this.pickTtlMs,
        files: [],
        rejected,
      };
    }

    let totalSizeBytes = 0;
    const seenRealPaths = new Set<string>();
    const candidateEntries: Array<{ previewId: string; identity: FileIdentity }> = [];

    for (const rawPath of dialogResult.filePaths) {
      const inspected = inspectFile(rawPath, this.fsOps, this.platform, false);
      if (!inspected.ok) {
        rejected.push({ reasonCode: inspected.reasonCode });
        continue;
      }
      const normalizedKey =
        this.platform === 'win32'
          ? inspected.identity.fullPath.toLowerCase()
          : inspected.identity.fullPath;
      if (seenRealPaths.has(normalizedKey)) {
        continue;
      }
      seenRealPaths.add(normalizedKey);
      totalSizeBytes += inspected.identity.size;
      candidateEntries.push({
        previewId: randomHex16(),
        identity: inspected.identity,
      });
    }

    if (totalSizeBytes > MATERIAL_MAX_TOTAL_BYTES) {
      rejected.push({ reasonCode: 'total_size_exceeded' });
      this.storePendingPick(pickToken, scopeSnapshot, genAtStart, entriesByPreviewId);
      return {
        ok: true,
        pickToken,
        expiresInMs: this.pickTtlMs,
        files: [],
        rejected,
      };
    }

    for (const item of candidateEntries) {
      entriesByPreviewId.set(item.previewId, item.identity);
      files.push({
        previewId: item.previewId,
        displayName: item.identity.displayName,
        ext: item.identity.ext,
        sizeBytes: item.identity.size,
      });
    }

    this.storePendingPick(pickToken, scopeSnapshot, genAtStart, entriesByPreviewId);
    return {
      ok: true,
      pickToken,
      expiresInMs: this.pickTtlMs,
      files,
      rejected,
    };
  }

  private storePendingPick(
    pickToken: string,
    scopeSnapshot: string,
    mainGen: number,
    entriesByPreviewId: Map<string, FileIdentity>,
  ): void {
    // Purge expired unconsumed picks opportunistically to stay bounded in memory
    const nowMs = this.now();
    for (const [key, state] of this.pendingPicks.entries()) {
      if (nowMs > state.expiresAt) {
        this.pendingPicks.delete(key);
      }
    }
    this.pendingPicks.set(pickToken, {
      pickToken,
      scopeSnapshot,
      expiresAt: nowMs + this.pickTtlMs,
      mainGen,
      entriesByPreviewId,
    });
  }

  authorize(event: MaterialEventLike, input: unknown): AgentMaterialAuthorizeResult {
    const mainWin = this.getMainWindow();
    if (!this.acceptsMainWindow(event, mainWin, true)) {
      return fail('invalid');
    }
    if (
      !withinByteLimit(input) ||
      !isPlainObject(input) ||
      !hasExactKeys(input, ['pickToken', 'scopeSnapshot', 'approvedPreviewIds'])
    ) {
      return fail('invalid');
    }
    const { pickToken, scopeSnapshot, approvedPreviewIds } = input;
    if (
      typeof pickToken !== 'string' ||
      !HEX32_RE.test(pickToken) ||
      typeof scopeSnapshot !== 'string' ||
      !HEX64_RE.test(scopeSnapshot) ||
      !Array.isArray(approvedPreviewIds) ||
      approvedPreviewIds.length > MATERIAL_MAX_FILES
    ) {
      return fail('invalid');
    }
    const seenPreviewIds = new Set<string>();
    for (const previewId of approvedPreviewIds) {
      if (
        typeof previewId !== 'string' ||
        !HEX32_RE.test(previewId) ||
        seenPreviewIds.has(previewId)
      ) {
        return fail('invalid');
      }
      seenPreviewIds.add(previewId);
    }

    if (this.revokedPickTokens.has(pickToken)) {
      return fail('revoked');
    }

    const pending = this.pendingPicks.get(pickToken);
    if (!pending) {
      return fail('stale');
    }
    // Single-use atomic consumption of pickToken
    this.pendingPicks.delete(pickToken);

    if (pending.mainGen !== this.mainGen) {
      addBounded(this.revokedPickTokens, pickToken);
      return fail('revoked');
    }
    if (this.now() > pending.expiresAt) {
      return fail('expired');
    }
    if (pending.scopeSnapshot !== scopeSnapshot) {
      return fail('invalid');
    }
    if (approvedPreviewIds.length === 0) {
      return fail('cancelled');
    }

    const selectedIdentities: FileIdentity[] = [];
    for (const previewId of approvedPreviewIds) {
      const entry = pending.entriesByPreviewId.get(previewId);
      if (!entry) {
        return fail('invalid');
      }
      selectedIdentities.push(entry);
    }

    const rejected: AgentMaterialRejectedEntry[] = [];
    const authorizedRecords: AuthorizedFileRecord[] = [];
    let totalBytes = 0;

    for (const entry of selectedIdentities) {
      const checked = inspectFile(entry.fullPath, this.fsOps, this.platform, true);
      if (!checked.ok) {
        rejected.push({ reasonCode: checked.reasonCode });
        continue;
      }
      const { identity, lines, contentSha256, byteLength } = checked;
      if (
        identity.dev !== entry.dev ||
        identity.ino !== entry.ino ||
        identity.size !== entry.size ||
        identity.mtimeMs !== entry.mtimeMs ||
        byteLength === undefined ||
        lines === undefined ||
        contentSha256 === undefined
      ) {
        rejected.push({ reasonCode: 'stale' });
        continue;
      }
      if (totalBytes + byteLength > MATERIAL_MAX_TOTAL_BYTES) {
        rejected.push({ reasonCode: 'total_size_exceeded' });
        continue;
      }
      totalBytes += byteLength;
      authorizedRecords.push({
        ...identity,
        materialRef: randomHex16(),
        lineCount: lines.length,
        contentSha256,
      });
    }

    if (authorizedRecords.length === 0) {
      const hasStale = rejected.some((r) => r.reasonCode === 'stale');
      return {
        ok: false,
        code: hasStale ? 'stale' : 'rejected',
        rejected,
      };
    }

    // Issuing a new grant automatically invalidates any previous grant for this window
    if (this.activeGrant) {
      addBounded(this.revokedGrantIds, this.activeGrant.grantId);
      this.activeGrant.files.length = 0;
      this.activeGrant = null;
    }

    const grantId = randomHex16();
    this.activeGrant = {
      grantId,
      scopeSnapshot,
      mainGen: this.mainGen,
      files: authorizedRecords,
    };

    const publicFiles: AgentMaterialAuthorizedFile[] = authorizedRecords.map((rec) => ({
      materialRef: rec.materialRef,
      displayName: rec.displayName,
      lineCount: rec.lineCount,
      contentSha256: rec.contentSha256,
    }));

    return {
      ok: true,
      grantId,
      scopeSnapshot,
      files: publicFiles,
      rejected,
    };
  }

  match(event: MaterialEventLike, input: unknown): AgentMaterialMatchResult {
    const mainWin = this.getMainWindow();
    if (!this.acceptsMainWindow(event, mainWin, true)) {
      return fail('invalid');
    }
    if (
      !withinByteLimit(input) ||
      !isPlainObject(input) ||
      !hasExactKeys(input, ['grantId', 'scopeSnapshot', 'categories'])
    ) {
      return fail('invalid');
    }
    const { grantId, scopeSnapshot, categories } = input;
    if (
      typeof grantId !== 'string' ||
      !HEX32_RE.test(grantId) ||
      typeof scopeSnapshot !== 'string' ||
      !HEX64_RE.test(scopeSnapshot) ||
      !Array.isArray(categories) ||
      categories.length === 0 ||
      categories.length > VALID_CATEGORIES.size
    ) {
      return fail('invalid');
    }
    const normalizedCategories: AgentMaterialCategory[] = [];
    const seenCategories = new Set<AgentMaterialCategory>();
    for (const rawCat of categories) {
      if (
        typeof rawCat !== 'string' ||
        !VALID_CATEGORIES.has(rawCat as AgentMaterialCategory) ||
        seenCategories.has(rawCat as AgentMaterialCategory)
      ) {
        return fail('invalid');
      }
      const cat = rawCat as AgentMaterialCategory;
      seenCategories.add(cat);
      normalizedCategories.push(cat);
    }

    if (this.revokedGrantIds.has(grantId)) {
      return fail('revoked');
    }
    if (this.staleGrantIds.has(grantId)) {
      return fail('stale');
    }
    if (!this.activeGrant || this.activeGrant.grantId !== grantId) {
      return fail('stale');
    }
    if (this.activeGrant.mainGen !== this.mainGen) {
      this.revokeAll();
      return fail('revoked');
    }
    if (this.activeGrant.scopeSnapshot !== scopeSnapshot) {
      this.markGrantStale();
      return fail('stale');
    }

    // Re-verify all authorized files on disk (TOCTOU protection) before returning any match
    const verifiedContents: Array<{ record: AuthorizedFileRecord; text: string }> = [];
    let totalBytes = 0;

    for (const record of this.activeGrant.files) {
      const checked = inspectFile(record.fullPath, this.fsOps, this.platform, true);
      if (
        !checked.ok ||
        checked.text === undefined ||
        checked.contentSha256 === undefined ||
        checked.byteLength === undefined ||
        checked.identity.dev !== record.dev ||
        checked.identity.ino !== record.ino ||
        checked.identity.size !== record.size ||
        checked.identity.mtimeMs !== record.mtimeMs ||
        checked.contentSha256 !== record.contentSha256
      ) {
        this.markGrantStale();
        return fail('stale');
      }
      totalBytes += checked.byteLength;
      if (totalBytes > MATERIAL_MAX_TOTAL_BYTES) {
        this.markGrantStale();
        return fail('stale');
      }
      verifiedContents.push({ record, text: checked.text });
    }

    const groupedFiles: AgentMaterialMatchedFile[] = verifiedContents.map(({ record, text }) => {
      const matches = matchFileCategories(text, record.ext, normalizedCategories);
      return {
        materialRef: record.materialRef,
        displayName: record.displayName,
        matches,
      };
    });

    return {
      ok: true,
      files: groupedFiles,
    };
  }

  private markGrantStale(): void {
    if (this.activeGrant) {
      addBounded(this.staleGrantIds, this.activeGrant.grantId);
      this.activeGrant.files.length = 0;
      this.activeGrant = null;
    }
  }

  revoke(event: MaterialEventLike, input?: unknown): AgentMaterialRevokeResult {
    const mainWin = this.getMainWindow();
    if (!this.acceptsMainWindow(event, mainWin, false)) {
      return fail('invalid');
    }

    let requestedGrantId: string | undefined;
    if (input !== undefined) {
      if (!withinByteLimit(input) || !isPlainObject(input)) {
        return fail('invalid');
      }
      const keys = Object.keys(input);
      if (keys.length === 1) {
        if (!hasExactKeys(input, ['grantId'])) {
          return fail('invalid');
        }
        if (input.grantId !== undefined) {
          if (typeof input.grantId !== 'string' || !HEX32_RE.test(input.grantId)) {
            return fail('invalid');
          }
          requestedGrantId = input.grantId;
        }
      } else if (keys.length > 1) {
        return fail('invalid');
      }
    }

    if (requestedGrantId === undefined) {
      this.revokeAll();
      return { ok: true };
    }

    if (this.activeGrant && this.activeGrant.grantId === requestedGrantId) {
      this.revokeAll();
      return { ok: true };
    }

    this.staleGrantIds.delete(requestedGrantId);
    addBounded(this.revokedGrantIds, requestedGrantId);
    if (!this.activeGrant) {
      for (const token of this.pendingPicks.keys()) {
        addBounded(this.revokedPickTokens, token);
      }
      this.pendingPicks.clear();
    }
    return { ok: true };
  }
}

export function registerAgentMaterial(options: {
  ipcMain: IpcMain;
  dialog: Dialog;
  getMainWindow: () => BrowserWindow | null;
  distIndexUrl: string;
}): AgentMaterialHost {
  const host = new AgentMaterialHost({
    getMainWindow: options.getMainWindow,
    distIndexUrl: options.distIndexUrl,
    showOpenDialog: (win, dialogOptions) =>
      options.dialog.showOpenDialog(win as BrowserWindow, dialogOptions),
  });

  const { ipcMain } = options;
  ipcMain.handle(MATERIAL_IPC_CHANNELS.PICK, (e: IpcMainInvokeEvent, input: unknown) =>
    host.pick(e, input),
  );
  ipcMain.handle(MATERIAL_IPC_CHANNELS.AUTHORIZE, (e: IpcMainInvokeEvent, input: unknown) =>
    host.authorize(e, input),
  );
  ipcMain.handle(MATERIAL_IPC_CHANNELS.MATCH, (e: IpcMainInvokeEvent, input: unknown) =>
    host.match(e, input),
  );
  ipcMain.handle(MATERIAL_IPC_CHANNELS.REVOKE, (e: IpcMainInvokeEvent, input?: unknown) =>
    host.revoke(e, input),
  );

  return host;
}

export function createAgentMaterialPreloadBridge(ipcRenderer: IpcRenderer): AgentMaterialBridge {
  return {
    pick: (input) => ipcRenderer.invoke(MATERIAL_IPC_CHANNELS.PICK, input),
    authorize: (input) => ipcRenderer.invoke(MATERIAL_IPC_CHANNELS.AUTHORIZE, input),
    match: (input) => ipcRenderer.invoke(MATERIAL_IPC_CHANNELS.MATCH, input),
    revoke: (input) => ipcRenderer.invoke(MATERIAL_IPC_CHANNELS.REVOKE, input),
  };
}
