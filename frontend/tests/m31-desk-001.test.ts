// @vitest-environment node
/**
 * Wave 31 / M31-DESK-001 Security, Isolation & Contract Verification Suite.
 *
 * Covers W31-03-01 .. W31-03-04:
 * - Controlled pick -> preview authorize -> grouped match -> idempotent revoke
 * - Build isolation, W31_LOCAL_FILES_BUILD / W28_WATCH_RELAY_BUILD / J4 mutual exclusion,
 *   3-layer main-window exclusivity (floating & splash windows receive zero file bridge)
 * - Complete 14-class rejection matrix + positive non-false-positive secret-regex coverage
 * - TOCTOU (dev/ino/size/mtimeMs/SHA-256), cross-window/unfocused replay, lifecycle & powerMonitor revoke
 */

import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { EventEmitter } from 'node:events';
import * as fs from 'node:fs';
import { createRequire } from 'node:module';
import * as os from 'node:os';
import * as path from 'node:path';
import { pathToFileURL } from 'node:url';
import * as vm from 'node:vm';
import { buildSync } from 'esbuild';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { OpenDialogOptions } from 'electron';
import {
  AgentMaterialHost,
  MATERIAL_IPC_CHANNELS,
  MATERIAL_MAX_FILE_BYTES,
  MATERIAL_MAX_SNIPPET_CHARS,
  MATERIAL_MAX_TOTAL_BYTES,
  MATERIAL_RESIDUAL_LIMITS,
  type MaterialFsOps,
  type MaterialWindowLike,
} from '../electron/agentMaterial';

const FRONTEND_DIR = path.resolve(__dirname, '..');
const SCOPE_SNAPSHOT = 'a'.repeat(64);
const SCOPE_SNAPSHOT_2 = 'b'.repeat(64);
const MAIN_URL = 'file:///app/dist/index.html';
const FLOATING_URL = `${MAIN_URL}?window=floating`;

const tempDirs: string[] = [];

function makeTempDir(prefix = 'mc-w31-desk-'): string {
  const raw = fs.mkdtempSync(path.join(os.tmpdir(), prefix));
  const real = fs.realpathSync.native(raw);
  tempDirs.push(real);
  return real;
}

function makeFakeMainWindow(
  url = MAIN_URL,
  options: { focused?: boolean; destroyed?: boolean } = {},
): MaterialWindowLike & { focused: boolean; destroyed: boolean } {
  const win = {
    focused: options.focused ?? true,
    destroyed: options.destroyed ?? false,
    isDestroyed() {
      return win.destroyed;
    },
    isFocused() {
      return win.focused;
    },
    webContents: {
      mainFrame: { url },
      getURL() {
        return url;
      },
    },
  };
  return win;
}

function makeEvent(win: MaterialWindowLike, overrideUrl?: string) {
  return {
    sender: win.webContents,
    senderFrame: overrideUrl ? { url: overrideUrl } : win.webContents.mainFrame,
  };
}

function makeSyntheticStat(overrides: Partial<ReturnType<MaterialFsOps['lstatSync']>> = {}) {
  return {
    isFile: () => true,
    isDirectory: () => false,
    isSymbolicLink: () => false,
    dev: 1,
    ino: 101,
    size: 64,
    mtimeMs: 1_700_000_000_000,
    ...overrides,
  };
}

afterEach(() => {
  while (tempDirs.length > 0) {
    const dir = tempDirs.pop()!;
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

describe('M31-DESK-001 (W31-03-01..04) Controlled Read-Only File Proxy', () => {
  it('W31-03-01: pick -> authorize -> grouped match (<=3 matches, <=7 lines, <=1200 chars, inCommentOrString) -> revoke', async () => {
    const dir = makeTempDir();
    const tsFile = path.join(dir, 'orderClose.ts');
    const pyFile = path.join(dir, 'seckill_job.py');

    // Note: includes >3 matching lines and a >1,200 char line with surrogate-pair emoji near boundary
    const longFiller = 'x'.repeat(1185) + '\uD83D\uDE80' + 'y'.repeat(100);
    const tsSource = [
      'export const ORDER_TIMEOUT_MINUTES = 30;',
      '// comment-only: ORDER_TIMEOUT_MINUTES = 15',
      'const msg = "queryPaymentStatus";',
      'export async function handleClose(orderId: string) {',
      '  const paid = await queryPaymentStatus(orderId);',
      '  if (!paid) {',
      `    await releaseInventory(orderId); // ${longFiller}`,
      '  }',
      '  // trailing releaseInventory note',
      '  const backupTimeoutMs = 15 * 60 * 1000;',
      '  const deadlineMinutes = 45;',
      '  return paid;',
      '}',
    ].join('\n');
    const pySource = [
      '"""',
      'release_stock docstring note',
      '"""',
      'def close_unpaid_order(order_id: str):',
      '    # query_payment_status comment',
      '    timeout_minutes = 15',
      '    return timeout_minutes',
    ].join('\n');

    fs.writeFileSync(tsFile, tsSource, 'utf8');
    fs.writeFileSync(pyFile, pySource, 'utf8');

    const readSpy = vi.fn<MaterialFsOps['readSync']>((fd, buf, off, len, pos) =>
      fs.readSync(fd, buf, off, len, pos),
    );

    const win = makeFakeMainWindow();
    const ev = makeEvent(win);
    const showOpenDialog = vi.fn<
      (w: MaterialWindowLike, options: OpenDialogOptions) => Promise<{ canceled: boolean; filePaths: string[] }>
    >(async () => ({
      canceled: false,
      filePaths: [tsFile, pyFile],
    }));

    const host = new AgentMaterialHost({
      getMainWindow: () => win,
      distIndexUrl: MAIN_URL,
      showOpenDialog,
      fsOps: { readSync: readSpy },
    });

    // 1. Pick: strips directories/absolute paths, uses openFile/multiSelections/dontAddToRecent, NEVER reads body
    const picked = await host.pick(ev, { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' });
    expect(showOpenDialog).toHaveBeenCalledTimes(1);
    const dialogOpts = showOpenDialog.mock.calls[0]?.[1];
    expect(dialogOpts?.properties).toEqual(['openFile', 'multiSelections', 'dontAddToRecent']);
    expect(dialogOpts?.properties).not.toContain('openDirectory');
    expect(readSpy).not.toHaveBeenCalled();

    expect(picked.ok).toBe(true);
    if (!picked.ok) return;
    expect(picked.pickToken).toMatch(/^[a-f0-9]{32}$/);
    expect(picked.expiresInMs).toBeLessThanOrEqual(60_000);
    expect(picked.rejected).toEqual([]);
    expect(picked.files.map((f) => ({ displayName: f.displayName, ext: f.ext }))).toEqual([
      { displayName: 'orderClose.ts', ext: '.ts' },
      { displayName: 'seckill_job.py', ext: '.py' },
    ]);
    const serializedPick = JSON.stringify(picked);
    expect(serializedPick).not.toContain(dir);
    expect(serializedPick).not.toContain('ORDER_TIMEOUT_MINUTES');

    // 2. Authorize: consumes pickToken once, returns materialRef/displayName/lineCount/contentSha256
    const auth = host.authorize(ev, {
      pickToken: picked.pickToken,
      scopeSnapshot: SCOPE_SNAPSHOT,
      approvedPreviewIds: picked.files.map((f) => f.previewId),
    });
    expect(auth.ok).toBe(true);
    if (!auth.ok) return;
    expect(auth.grantId).toMatch(/^[a-f0-9]{32}$/);
    expect(auth.files).toHaveLength(2);
    expect(auth.files[0].displayName).toBe('orderClose.ts');
    expect(auth.files[0].lineCount).toBe(13);
    expect(auth.files[0].contentSha256).toBe(
      createHash('sha256').update(Buffer.from(tsSource, 'utf8')).digest('hex'),
    );

    // Single-use pickToken replay fails
    expect(
      host.authorize(ev, {
        pickToken: picked.pickToken,
        scopeSnapshot: SCOPE_SNAPSHOT,
        approvedPreviewIds: picked.files.map((f) => f.previewId),
      }),
    ).toEqual({ ok: false, code: 'stale' });

    // 3. Match: grouped by file, <=3 matches per file, <=7 lines, <=1,200 UTF-16 chars, inCommentOrString accurate
    const matched = host.match(ev, {
      grantId: auth.grantId,
      scopeSnapshot: SCOPE_SNAPSHOT,
      categories: ['timeout_constant', 'payment_status_query', 'inventory_release'],
    });
    expect(matched.ok).toBe(true);
    if (!matched.ok) return;
    expect(matched.files).toHaveLength(2);

    const tsGroup = matched.files.find((f) => f.displayName === 'orderClose.ts')!;
    expect(tsGroup.materialRef).toBe(auth.files[0].materialRef);
    expect(tsGroup.matches.length).toBeLessThanOrEqual(3);
    expect(tsGroup.matches.map((m) => m.category)).toEqual([
      'timeout_constant',
      'payment_status_query',
      'inventory_release',
    ]);
    for (const m of tsGroup.matches) {
      expect(m.lineNumber).toBeGreaterThanOrEqual(1);
      expect(m.lineNumber - m.startLine).toBeLessThanOrEqual(3);
      expect(m.endLine - m.lineNumber).toBeLessThanOrEqual(3);
      expect(m.endLine - m.startLine + 1).toBeLessThanOrEqual(7);
      expect(m.snippet.length).toBeLessThanOrEqual(MATERIAL_MAX_SNIPPET_CHARS);
      expect(m.inCommentOrString).toBe(false);
    }

    const pyGroup = matched.files.find((f) => f.displayName === 'seckill_job.py')!;
    expect(pyGroup.matches.length).toBe(3);
    const pyDocMatch = pyGroup.matches.find((m) => m.category === 'inventory_release')!;
    const pyCommentMatch = pyGroup.matches.find((m) => m.category === 'payment_status_query')!;
    const pyCodeMatch = pyGroup.matches.find((m) => m.category === 'timeout_constant')!;
    expect(pyDocMatch.inCommentOrString).toBe(true);
    expect(pyCommentMatch.inCommentOrString).toBe(true);
    expect(pyCodeMatch.inCommentOrString).toBe(false);
    expect(JSON.stringify(matched)).not.toContain(dir);

    // Surrogate-pair truncation check: never leave an unpaired high surrogate at end
    const invSnippet = tsGroup.matches.find((m) => m.category === 'inventory_release')!.snippet;
    expect(invSnippet.length).toBeLessThanOrEqual(1200);
    const lastUnit = invSnippet.charCodeAt(invSnippet.length - 1);
    expect(lastUnit >= 0xd800 && lastUnit <= 0xdbff).toBe(false);

    // Comment-only & string-only file marks all hits inCommentOrString = true
    const commentFile = path.join(dir, 'commentsOnly.ts');
    fs.writeFileSync(
      commentFile,
      [
        '// ORDER_TIMEOUT_MINUTES = 30',
        '/* queryPaymentStatus(orderId) */',
        'const label = `releaseInventory`;',
      ].join('\n'),
      'utf8',
    );
    showOpenDialog.mockResolvedValueOnce({ canceled: false, filePaths: [commentFile] });
    const pickComment = await host.pick(ev, { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' });
    expect(pickComment.ok).toBe(true);
    if (!pickComment.ok) return;
    const authComment = host.authorize(ev, {
      pickToken: pickComment.pickToken,
      scopeSnapshot: SCOPE_SNAPSHOT,
      approvedPreviewIds: [pickComment.files[0].previewId],
    });
    expect(authComment.ok).toBe(true);
    if (!authComment.ok) return;

    // New authorize automatically invalidated old grantId
    expect(
      host.match(ev, {
        grantId: auth.grantId,
        scopeSnapshot: SCOPE_SNAPSHOT,
        categories: ['timeout_constant'],
      }),
    ).toEqual({ ok: false, code: 'revoked' });

    const commentMatched = host.match(ev, {
      grantId: authComment.grantId,
      scopeSnapshot: SCOPE_SNAPSHOT,
      categories: ['timeout_constant', 'payment_status_query', 'inventory_release'],
    });
    expect(commentMatched.ok).toBe(true);
    if (!commentMatched.ok) return;
    expect(commentMatched.files[0].matches).toHaveLength(3);
    expect(commentMatched.files[0].matches.every((m) => m.inCommentOrString)).toBe(true);

    // 4. Revoke: idempotent and forces old grantId & unconsumed pickToken to return 'revoked'
    showOpenDialog.mockResolvedValueOnce({ canceled: false, filePaths: [tsFile] });
    const unconsumedPick = await host.pick(ev, { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' });
    expect(unconsumedPick.ok).toBe(true);
    if (!unconsumedPick.ok) return;

    expect(host.revoke(ev, { grantId: authComment.grantId })).toEqual({ ok: true });
    expect(host.revoke(ev, {})).toEqual({ ok: true }); // idempotent
    expect(
      host.match(ev, {
        grantId: authComment.grantId,
        scopeSnapshot: SCOPE_SNAPSHOT,
        categories: ['timeout_constant'],
      }),
    ).toEqual({ ok: false, code: 'revoked' });
    expect(
      host.authorize(ev, {
        pickToken: unconsumedPick.pickToken,
        scopeSnapshot: SCOPE_SNAPSHOT,
        approvedPreviewIds: [unconsumedPick.files[0].previewId],
      }),
    ).toEqual({ ok: false, code: 'revoked' });
  });

  it('W31-03-01b: expired pickToken returns expired and mismatched scopeSnapshot returns invalid', async () => {
    const dir = makeTempDir();
    const f = path.join(dir, 'sample.ts');
    fs.writeFileSync(f, 'export const timeoutMs = 1000;\n', 'utf8');
    let clock = 1_000_000;
    const win = makeFakeMainWindow();
    const ev = makeEvent(win);

    const host = new AgentMaterialHost({
      getMainWindow: () => win,
      distIndexUrl: MAIN_URL,
      now: () => clock,
      showOpenDialog: async () => ({ canceled: false, filePaths: [f] }),
    });

    const p1 = await host.pick(ev, { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' });
    expect(p1.ok).toBe(true);
    if (!p1.ok) return;

    // Mismatched scopeSnapshot rejected
    expect(
      host.authorize(ev, {
        pickToken: p1.pickToken,
        scopeSnapshot: SCOPE_SNAPSHOT_2,
        approvedPreviewIds: [p1.files[0].previewId],
      }),
    ).toEqual({ ok: false, code: 'invalid' });

    // Expired pickToken rejected
    const p2 = await host.pick(ev, { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' });
    expect(p2.ok).toBe(true);
    if (!p2.ok) return;
    clock += 60_001;
    expect(
      host.authorize(ev, {
        pickToken: p2.pickToken,
        scopeSnapshot: SCOPE_SNAPSHOT,
        approvedPreviewIds: [p2.files[0].previewId],
      }),
    ).toEqual({ ok: false, code: 'expired' });
  });

  it('W31-03-03: enforces full 14-class rejection matrix without false-positive on task-id/disk-usage/ask-user/risk-level', async () => {
    const dir = makeTempDir();
    const win = makeFakeMainWindow();
    const ev = makeEvent(win);

    // Honest residual limits documented
    expect(MATERIAL_RESIDUAL_LIMITS).toEqual({
      DRIVE_FIXED: 'RESIDUAL_LIMIT / NOT_ENFORCED_WITHOUT_NATIVE_API',
      FILE_ATTRIBUTE_HIDDEN: 'RESIDUAL_LIMIT / NOT_ENFORCED_WITHOUT_NATIVE_API',
    });

    // Rule 1: user cancels native dialog or rejects preview confirmation
    const cancelHost = new AgentMaterialHost({
      getMainWindow: () => win,
      distIndexUrl: MAIN_URL,
      showOpenDialog: async () => ({ canceled: true, filePaths: [] }),
    });
    expect(await cancelHost.pick(ev, { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' })).toEqual({
      ok: false,
      code: 'cancelled',
    });

    const validFile = path.join(dir, 'order_rules.ts');
    fs.writeFileSync(
      validFile,
      [
        '// Benign identifiers that contain "sk-" substring across word boundary:',
        'export const taskId = "task-id-1234567890abcdef";',
        'export const diskUsage = "disk-usage-1234567890abcdef";',
        'export const askUser = "ask-user-1234567890abcdef";',
        'export const riskLevel = "risk-level-1234567890abcdef";',
        'export const ORDER_TIMEOUT_MINUTES = 30;',
      ].join('\n'),
      'utf8',
    );
    const previewRejectHost = new AgentMaterialHost({
      getMainWindow: () => win,
      distIndexUrl: MAIN_URL,
      showOpenDialog: async () => ({ canceled: false, filePaths: [validFile] }),
    });
    const pickValid = await previewRejectHost.pick(ev, {
      scopeSnapshot: SCOPE_SNAPSHOT,
      purpose: 'impact_check',
    });
    expect(pickValid.ok).toBe(true);
    if (!pickValid.ok) return;
    // Rule 1b: user rejects preview confirmation (empty approvedPreviewIds)
    expect(
      previewRejectHost.authorize(ev, {
        pickToken: pickValid.pickToken,
        scopeSnapshot: SCOPE_SNAPSHOT,
        approvedPreviewIds: [],
      }),
    ).toEqual({ ok: false, code: 'cancelled' });

    // Rule 8 positive check: task-id / disk-usage / ask-user / risk-level MUST NOT false-positive
    const pickValid2 = await previewRejectHost.pick(ev, {
      scopeSnapshot: SCOPE_SNAPSHOT,
      purpose: 'impact_check',
    });
    expect(pickValid2.ok).toBe(true);
    if (!pickValid2.ok) return;
    const authPositive = previewRejectHost.authorize(ev, {
      pickToken: pickValid2.pickToken,
      scopeSnapshot: SCOPE_SNAPSHOT,
      approvedPreviewIds: [pickValid2.files[0].previewId],
    });
    expect(authPositive.ok).toBe(true);

    // Rule 2: renderer injects path / filePath / dir / unknown keys / >8,192 B
    expect(
      await previewRejectHost.pick(ev, {
        scopeSnapshot: SCOPE_SNAPSHOT,
        purpose: 'impact_check',
        path: validFile,
      }),
    ).toEqual({ ok: false, code: 'invalid' });
    expect(
      previewRejectHost.authorize(ev, {
        pickToken: '1'.repeat(32),
        scopeSnapshot: SCOPE_SNAPSHOT,
        approvedPreviewIds: [],
        filePath: validFile,
      }),
    ).toEqual({ ok: false, code: 'invalid' });
    expect(
      previewRejectHost.match(ev, {
        grantId: '1'.repeat(32),
        scopeSnapshot: SCOPE_SNAPSHOT,
        categories: ['timeout_constant'],
        dir,
      }),
    ).toEqual({ ok: false, code: 'invalid' });
    expect(
      previewRejectHost.revoke(ev, { grantId: '1'.repeat(32), path: 'C:\\x.ts' }),
    ).toEqual({ ok: false, code: 'invalid' });
    expect(
      await previewRejectHost.pick(ev, {
        scopeSnapshot: SCOPE_SNAPSHOT,
        purpose: 'impact_check',
        extra: 'x'.repeat(9000),
      }),
    ).toEqual({ ok: false, code: 'invalid' });

    // Rule 3 (directory & non-regular), Rule 7 (hidden file & dot dir), Rule 8 (sensitive names),
    // Rule 9 (binary / invalid UTF-8), Rule 10 (quota), Rule 11 (disallowed ext & double ext)
    const subDir = path.join(dir, 'subdir');
    const dotDir = path.join(dir, '.git');
    fs.mkdirSync(subDir);
    fs.mkdirSync(dotDir);

    const hiddenFile = path.join(dir, '.env.ts');
    const dotDirFile = path.join(dotDir, 'hook.ts');
    const secretNameFile = path.join(dir, 'auth_token.ts');
    const passwordNameFile = path.join(dir, 'db_password.py');
    const credNameFile = path.join(dir, 'credential_helper.java');
    const rsaNameFile = path.join(dir, 'id_rsa.ts');
    const doubleExtKeyFile = path.join(dir, 'server.key.js');
    const doubleExtEnvTxt = path.join(dir, 'prod.env.txt');
    const disallowedExtFile = path.join(dir, 'notes.md');
    const oversizedFile = path.join(dir, 'oversized.ts');

    fs.writeFileSync(hiddenFile, 'export const a = 1;\n', 'utf8');
    fs.writeFileSync(dotDirFile, 'export const a = 1;\n', 'utf8');
    fs.writeFileSync(secretNameFile, 'export const a = 1;\n', 'utf8');
    fs.writeFileSync(passwordNameFile, 'a = 1\n', 'utf8');
    fs.writeFileSync(credNameFile, 'class A {}\n', 'utf8');
    fs.writeFileSync(rsaNameFile, 'export const a = 1;\n', 'utf8');
    fs.writeFileSync(doubleExtKeyFile, 'export const a = 1;\n', 'utf8');
    fs.writeFileSync(doubleExtEnvTxt, 'SECRET=1\n', 'utf8');
    fs.writeFileSync(disallowedExtFile, '# readme\n', 'utf8');
    fs.writeFileSync(oversizedFile, 'x'.repeat(MATERIAL_MAX_FILE_BYTES + 1), 'utf8');

    const badBatchHost = new AgentMaterialHost({
      getMainWindow: () => win,
      distIndexUrl: MAIN_URL,
      showOpenDialog: async () => ({
        canceled: false,
        filePaths: [subDir, hiddenFile, dotDirFile, secretNameFile, oversizedFile],
      }),
    });
    const badPick1 = await badBatchHost.pick(ev, {
      scopeSnapshot: SCOPE_SNAPSHOT,
      purpose: 'impact_check',
    });
    expect(badPick1.ok).toBe(true);
    if (!badPick1.ok) return;
    expect(badPick1.files).toEqual([]);
    expect(badPick1.rejected.map((r) => r.reasonCode)).toEqual([
      'directory',
      'hidden_path',
      'hidden_path',
      'sensitive_file',
      'file_too_large',
    ]);

    const badBatchHost2 = new AgentMaterialHost({
      getMainWindow: () => win,
      distIndexUrl: MAIN_URL,
      showOpenDialog: async () => ({
        canceled: false,
        filePaths: [passwordNameFile, credNameFile, rsaNameFile, doubleExtKeyFile, disallowedExtFile],
      }),
    });
    const badPick2 = await badBatchHost2.pick(ev, {
      scopeSnapshot: SCOPE_SNAPSHOT,
      purpose: 'impact_check',
    });
    expect(badPick2.ok).toBe(true);
    if (!badPick2.ok) return;
    expect(badPick2.files).toEqual([]);
    expect(badPick2.rejected.map((r) => r.reasonCode)).toEqual([
      'sensitive_file',
      'sensitive_file',
      'sensitive_file',
      'sensitive_file',
      'disallowed_extension',
    ]);

    // Double-extension .env.txt
    const envTxtHost = new AgentMaterialHost({
      getMainWindow: () => win,
      distIndexUrl: MAIN_URL,
      showOpenDialog: async () => ({ canceled: false, filePaths: [doubleExtEnvTxt] }),
    });
    const envTxtPick = await envTxtHost.pick(ev, { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' });
    expect(envTxtPick.ok && envTxtPick.files.length === 0 && envTxtPick.rejected[0]?.reasonCode).toBe(
      'sensitive_file',
    );

    // Rule 10: >5 files and >1 MiB total quota
    const sixFiles: string[] = [];
    for (let i = 0; i < 6; i += 1) {
      const p = path.join(dir, `f${i}.ts`);
      fs.writeFileSync(p, `export const timeout_${i} = ${i};\n`, 'utf8');
      sixFiles.push(p);
    }
    const sixHost = new AgentMaterialHost({
      getMainWindow: () => win,
      distIndexUrl: MAIN_URL,
      showOpenDialog: async () => ({ canceled: false, filePaths: sixFiles }),
    });
    const sixPick = await sixHost.pick(ev, { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' });
    expect(sixPick.ok).toBe(true);
    if (!sixPick.ok) return;
    expect(sixPick.files).toEqual([]);
    expect(sixPick.rejected).toEqual([{ reasonCode: 'too_many_files' }]);

    const bigFiveFiles: string[] = [];
    for (let i = 0; i < 5; i += 1) {
      const p = path.join(dir, `big_${i}.ts`);
      fs.writeFileSync(p, 'a'.repeat(220_000), 'utf8'); // 5 * 220,000 = 1,100,000 > 1 MiB
      bigFiveFiles.push(p);
    }
    expect(5 * 220_000).toBeGreaterThan(MATERIAL_MAX_TOTAL_BYTES);
    const totalHost = new AgentMaterialHost({
      getMainWindow: () => win,
      distIndexUrl: MAIN_URL,
      showOpenDialog: async () => ({ canceled: false, filePaths: bigFiveFiles }),
    });
    const totalPick = await totalHost.pick(ev, { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' });
    expect(totalPick.ok).toBe(true);
    if (!totalPick.ok) return;
    expect(totalPick.files).toEqual([]);
    expect(totalPick.rejected).toEqual([{ reasonCode: 'total_size_exceeded' }]);

    // Rule 8 content sentinels & Rule 9 binary / invalid UTF-8 rejected on authorize (0 grant issued)
    const pemContentFile = path.join(dir, 'pem_leak.ts');
    const skContentFile = path.join(dir, 'sk_leak.ts');
    const skProjContentFile = path.join(dir, 'sk_proj_leak.ts');
    const nulByteFile = path.join(dir, 'nul_binary.ts');
    const badUtf8File = path.join(dir, 'bad_utf8.ts');
    fs.writeFileSync(pemContentFile, 'const k = "-----BEGIN PRIVATE KEY-----";\n', 'utf8');
    fs.writeFileSync(skContentFile, 'const k = "sk-1234567890abcdef";\n', 'utf8');
    fs.writeFileSync(skProjContentFile, 'const k = "sk-proj-1234567890abcdef";\n', 'utf8');
    fs.writeFileSync(nulByteFile, Buffer.from([0x61, 0x00, 0x62]));
    fs.writeFileSync(badUtf8File, Buffer.from([0xff, 0xfe, 0x80, 0x81]));

    for (const [badFile, expectedReason] of [
      [pemContentFile, 'sensitive_content'],
      [skContentFile, 'sensitive_content'],
      [skProjContentFile, 'sensitive_content'],
      [nulByteFile, 'binary_or_invalid_utf8'],
      [badUtf8File, 'binary_or_invalid_utf8'],
    ] as const) {
      const h = new AgentMaterialHost({
        getMainWindow: () => win,
        distIndexUrl: MAIN_URL,
        showOpenDialog: async () => ({ canceled: false, filePaths: [badFile] }),
      });
      const pk = await h.pick(ev, { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' });
      expect(pk.ok).toBe(true);
      if (!pk.ok) return;
      const au = h.authorize(ev, {
        pickToken: pk.pickToken,
        scopeSnapshot: SCOPE_SNAPSHOT,
        approvedPreviewIds: [pk.files[0].previewId],
      });
      expect(au).toEqual({
        ok: false,
        code: 'rejected',
        rejected: [{ reasonCode: expectedReason }],
      });
    }

    // Rule 3 non-regular file (FIFO/socket), Rule 4 symlink/junction, Rule 5 Windows UNC/device/reserved/ADS/8.3/subst, Rule 6 non-local
    const winFakeFs: Partial<MaterialFsOps> = {
      lstatSync: (p: string) => {
        if (p === 'C:\\repo\\link.ts' || p === 'C:\\repo\\junc') {
          return makeSyntheticStat({ isFile: () => p.endsWith('.ts'), isDirectory: () => !p.endsWith('.ts'), isSymbolicLink: () => true });
        }
        if (p === 'C:\\repo\\fifo.ts') {
          return makeSyntheticStat({ isFile: () => false, isDirectory: () => false });
        }
        if (p.endsWith('.ts')) {
          return makeSyntheticStat({ isFile: () => true, isDirectory: () => false });
        }
        return makeSyntheticStat({ isFile: () => false, isDirectory: () => true });
      },
      realpathSyncNative: (p: string) => {
        if (p === 'C:\\PROGRA~1\\app\\a.ts') return 'C:\\Program Files\\app\\a.ts';
        if (p === 'X:\\app\\a.ts') return 'C:\\real\\app\\a.ts';
        if (p === 'C:\\repo\\junc\\a.ts') return 'C:\\other\\a.ts';
        return p;
      },
      openSync: () => 42,
      fstatSync: () => makeSyntheticStat({ isFile: () => true, size: 16 }),
      closeSync: () => {},
    };

    const winNegativeMatrix: Array<[string, string]> = [
      ['\\\\server\\share\\order.ts', 'unc_or_network_path'],
      ['//server/share/order.ts', 'unc_or_network_path'],
      ['\\\\.\\C:\\repo\\order.ts', 'device_path'],
      ['\\\\?\\C:\\repo\\order.ts', 'device_path'],
      ['C:\\repo\\CON.ts', 'reserved_device_name'],
      ['C:\\repo\\NUL.py', 'reserved_device_name'],
      ['C:\\repo\\COM1.js', 'reserved_device_name'],
      ['C:\\repo\\LPT9.java', 'reserved_device_name'],
      ['C:\\CON\\order.ts', 'reserved_device_name'],
      ['C:\\repo\\order.ts:hidden', 'ntfs_ads'],
      ['C:\\repo\\dir:ads\\order.ts', 'ntfs_ads'],
      ['C:\\PROGRA~1\\app\\a.ts', 'path_alias_or_short_name'],
      ['X:\\app\\a.ts', 'path_alias_or_short_name'],
      ['C:\\repo\\link.ts', 'symlink_or_reparse'],
      ['C:\\repo\\junc\\a.ts', 'symlink_or_reparse'],
      ['C:\\repo\\fifo.ts', 'not_regular_file'],
      ['/etc/passwd.ts', 'non_local_path'],
      ['file:///C:/repo/order.ts', 'non_local_path'],
      ['C:/repo/order.ts', 'non_local_path'],
      ['relative\\order.ts', 'non_local_path'],
    ];

    for (const [badPath, expectedReason] of winNegativeMatrix) {
      const h = new AgentMaterialHost({
        getMainWindow: () => win,
        distIndexUrl: MAIN_URL,
        platform: 'win32',
        fsOps: winFakeFs,
        showOpenDialog: async () => ({ canceled: false, filePaths: [badPath] }),
      });
      const pk = await h.pick(ev, { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' });
      expect(pk.ok, badPath).toBe(true);
      if (!pk.ok) continue;
      expect(pk.files, badPath).toEqual([]);
      expect(pk.rejected, badPath).toEqual([{ reasonCode: expectedReason }]);
    }
  });

  it('W31-03-04: rejects TOCTOU file tampering/replacement/deletion and cross-window/unfocused replay', async () => {
    const dir = makeTempDir();
    const targetFile = path.join(dir, 'toctou.ts');
    const initialBody = 'export const ORDER_TIMEOUT_MINUTES = 30;\n';
    const tamperedSameSize = 'export const ORDER_TIMEOUT_MINUTES = 15;\n';
    expect(Buffer.byteLength(initialBody)).toBe(Buffer.byteLength(tamperedSameSize));

    fs.writeFileSync(targetFile, initialBody, 'utf8');
    const win = makeFakeMainWindow();
    const ev = makeEvent(win);

    const host = new AgentMaterialHost({
      getMainWindow: () => win,
      distIndexUrl: MAIN_URL,
      showOpenDialog: async () => ({ canceled: false, filePaths: [targetFile] }),
    });

    // Cross-window, floating URL, subframe, destroyed, unfocused rejections (Rule 13)
    const floatingWin = makeFakeMainWindow(FLOATING_URL);
    const otherWin = makeFakeMainWindow(MAIN_URL);
    expect(
      await host.pick(makeEvent(floatingWin), { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' }),
    ).toEqual({ ok: false, code: 'invalid' });
    expect(
      await host.pick(makeEvent(otherWin), { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' }),
    ).toEqual({ ok: false, code: 'invalid' });
    expect(
      await host.pick(makeEvent(win, FLOATING_URL), { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' }),
    ).toEqual({ ok: false, code: 'invalid' });
    expect(
      await host.pick(
        { sender: win.webContents, senderFrame: { url: MAIN_URL } }, // subframe spoof
        { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' },
      ),
    ).toEqual({ ok: false, code: 'invalid' });

    win.focused = false;
    expect(
      await host.pick(ev, { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' }),
    ).toEqual({ ok: false, code: 'invalid' });
    // revoke MUST still work when unfocused, as long as sender/frame/URL match main window
    expect(host.revoke(ev, {})).toEqual({ ok: true });
    win.focused = true;

    // Authorize clean file
    const picked = await host.pick(ev, { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' });
    expect(picked.ok).toBe(true);
    if (!picked.ok) return;
    const auth = host.authorize(ev, {
      pickToken: picked.pickToken,
      scopeSnapshot: SCOPE_SNAPSHOT,
      approvedPreviewIds: [picked.files[0].previewId],
    });
    expect(auth.ok).toBe(true);
    if (!auth.ok) return;

    // Unfocused match rejected without losing grant when untouched
    win.focused = false;
    expect(
      host.match(ev, {
        grantId: auth.grantId,
        scopeSnapshot: SCOPE_SNAPSHOT,
        categories: ['timeout_constant'],
      }),
    ).toEqual({ ok: false, code: 'invalid' });
    expect(
      host.match(makeEvent(floatingWin), {
        grantId: auth.grantId,
        scopeSnapshot: SCOPE_SNAPSHOT,
        categories: ['timeout_constant'],
      }),
    ).toEqual({ ok: false, code: 'invalid' });
    win.focused = true;

    // Tamper on disk keeping EXACT SAME byte length AND preserving mtimeMs -> SHA-256 TOCTOU detects it!
    const origStat = fs.statSync(targetFile);
    fs.writeFileSync(targetFile, tamperedSameSize, 'utf8');
    fs.utimesSync(targetFile, origStat.atime, origStat.mtime);

    expect(
      host.match(ev, {
        grantId: auth.grantId,
        scopeSnapshot: SCOPE_SNAPSHOT,
        categories: ['timeout_constant'],
      }),
    ).toEqual({ ok: false, code: 'stale' });
    // Subsequent call after TOCTOU drift remains invalidated ('stale')
    expect(
      host.match(ev, {
        grantId: auth.grantId,
        scopeSnapshot: SCOPE_SNAPSHOT,
        categories: ['timeout_constant'],
      }),
    ).toEqual({ ok: false, code: 'stale' });

    // Re-authorize, then delete file -> TOCTOU stale
    const p2 = await host.pick(ev, { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' });
    expect(p2.ok).toBe(true);
    if (!p2.ok) return;
    const a2 = host.authorize(ev, {
      pickToken: p2.pickToken,
      scopeSnapshot: SCOPE_SNAPSHOT,
      approvedPreviewIds: [p2.files[0].previewId],
    });
    expect(a2.ok).toBe(true);
    if (!a2.ok) return;
    fs.unlinkSync(targetFile);
    expect(
      host.match(ev, {
        grantId: a2.grantId,
        scopeSnapshot: SCOPE_SNAPSHOT,
        categories: ['timeout_constant'],
      }),
    ).toEqual({ ok: false, code: 'stale' });
  });

  it('W31-03-02: isolates preload bundles, enforces main-window-only exposure, rejects J4+W31, and wires main.ts lifecycle/powerMonitor revocations', async () => {
    const outDir = makeTempDir('mc-w31-bundle-');

    // 1. Channel names live EXCLUSIVELY in agentMaterial.ts
    for (const rel of [
      'electron/main.ts',
      'electron/preload.ts',
      'electron/w31MaterialBridge.ts',
      'electron/types.ts',
      'src/types/bridge.ts',
    ]) {
      const content = fs.readFileSync(path.join(FRONTEND_DIR, rel), 'utf8');
      expect(content, rel).not.toContain('w31:material-');
    }
    const agentSrc = fs.readFileSync(path.join(FRONTEND_DIR, 'electron/agentMaterial.ts'), 'utf8');
    for (const ch of Object.values(MATERIAL_IPC_CHANNELS)) {
      expect(agentSrc).toContain(ch);
    }

    // 2. Build ordinary preload (W31=false), W31-only preload, and W28+W31 preload via esbuild
    const ordinaryPreloadPath = path.join(outDir, 'preload.js');
    const w31PreloadPath = path.join(outDir, 'w31MaterialPreload.js');
    const combinedPreloadPath = path.join(outDir, 'w31CombinedPreload.js');
    const w31MainPath = path.join(outDir, 'w31Main.js');

    buildSync({
      entryPoints: [path.join(FRONTEND_DIR, 'electron/preload.ts')],
      outfile: ordinaryPreloadPath,
      platform: 'node',
      format: 'cjs',
      bundle: true,
      target: 'node20',
      external: ['electron'],
      define: { J4_BUILD_ENABLED: 'false', W28_WATCH_RELAY_BUILD: 'false', W31_LOCAL_FILES_BUILD: 'false' },
      minifySyntax: true,
    });
    buildSync({
      entryPoints: [path.join(FRONTEND_DIR, 'electron/preload.ts')],
      outfile: w31PreloadPath,
      platform: 'node',
      format: 'cjs',
      bundle: true,
      target: 'node20',
      external: ['electron'],
      define: { J4_BUILD_ENABLED: 'false', W28_WATCH_RELAY_BUILD: 'false', W31_LOCAL_FILES_BUILD: 'true' },
      inject: [path.join(FRONTEND_DIR, 'electron/w31MaterialBridge.ts')],
      minifySyntax: true,
      treeShaking: true,
    });
    buildSync({
      entryPoints: [path.join(FRONTEND_DIR, 'electron/preload.ts')],
      outfile: combinedPreloadPath,
      platform: 'node',
      format: 'cjs',
      bundle: true,
      target: 'node20',
      external: ['electron'],
      define: { J4_BUILD_ENABLED: 'false', W28_WATCH_RELAY_BUILD: 'true', W31_LOCAL_FILES_BUILD: 'true' },
      inject: [
        path.join(FRONTEND_DIR, 'electron/w28WatchBridge.ts'),
        path.join(FRONTEND_DIR, 'electron/w31MaterialBridge.ts'),
      ],
      minifySyntax: true,
      treeShaking: true,
    });
    buildSync({
      entryPoints: [path.join(FRONTEND_DIR, 'electron/main.ts')],
      outfile: w31MainPath,
      platform: 'node',
      format: 'cjs',
      bundle: true,
      target: 'node20',
      external: ['electron', 'electron-updater'],
      define: { J4_BUILD_ENABLED: 'false', W28_WATCH_RELAY_BUILD: 'false', W31_LOCAL_FILES_BUILD: 'true' },
      minifySyntax: true,
    });

    const ordinaryCode = fs.readFileSync(ordinaryPreloadPath, 'utf8');
    expect(ordinaryCode).not.toMatch(/w31:material-/);

    for (const p of [w31PreloadPath, combinedPreloadPath]) {
      const code = fs.readFileSync(p, 'utf8');
      expect(code).not.toMatch(/require\((?!['"]electron['"])/);
      expect(code).not.toMatch(/decisionMemory|X-MC-J4-Capability|J4\/1 /);
      for (const ch of Object.values(MATERIAL_IPC_CHANNELS)) {
        expect(code).toContain(ch);
      }
    }

    // Evaluate preload in simulated sandbox to verify 2nd layer (location/frame/query guards)
    const rendererNotifications = new EventEmitter();
    const dispatchEvent = vi.fn();
    function runPreloadBundle(bundlePath: string, opts: { protocol: string; search: string; isMainFrame: boolean }) {
      const exposed: Record<string, unknown> = {};
      const code = fs.readFileSync(bundlePath, 'utf8');
      const fn = new vm.Script(code, { filename: bundlePath });
      const sandbox = {
        require: (mod: string) => {
          if (mod !== 'electron') throw new Error(`Forbidden require(${mod})`);
          return {
            contextBridge: {
              exposeInMainWorld: (key: string, val: unknown) => {
                exposed[key] = val;
              },
            },
            ipcRenderer: {
              invoke: vi.fn(),
              on: rendererNotifications.on.bind(rendererNotifications),
              removeListener: vi.fn(),
            },
          };
        },
        window: { dispatchEvent },
        Event,
        process: { isMainFrame: opts.isMainFrame, argv: [] },
        location: { protocol: opts.protocol, search: opts.search },
        URLSearchParams,
        exports: {},
        module: { exports: {} },
      };
      fn.runInNewContext(sandbox);
      return exposed.copilotBridge as Record<string, unknown>;
    }

    // Ordinary preload never exposes agentMaterial even on main file: window
    expect(
      runPreloadBundle(ordinaryPreloadPath, { protocol: 'file:', search: '', isMainFrame: true }).agentMaterial,
    ).toBeUndefined();
    // W31 preload exposes agentMaterial ONLY on main frame + file: + no ?window=
    expect(
      runPreloadBundle(w31PreloadPath, { protocol: 'file:', search: '', isMainFrame: true }).agentMaterial,
    ).toBeDefined();
    expect(
      runPreloadBundle(w31PreloadPath, { protocol: 'file:', search: '?window=floating', isMainFrame: true })
        .agentMaterial,
    ).toBeUndefined();
    expect(
      runPreloadBundle(w31PreloadPath, { protocol: 'file:', search: '', isMainFrame: false }).agentMaterial,
    ).toBeUndefined();
    expect(
      runPreloadBundle(w31PreloadPath, { protocol: 'http:', search: '', isMainFrame: true }).agentMaterial,
    ).toBeUndefined();
    // Combined W28+W31 preload exposes both watch & agentMaterial on main, and ONLY watch on floating
    const combinedMainBridge = runPreloadBundle(combinedPreloadPath, {
      protocol: 'file:',
      search: '',
      isMainFrame: true,
    });
    expect(combinedMainBridge.watch).toBeDefined();
    expect(combinedMainBridge.agentMaterial).toBeDefined();
    const combinedFloatBridge = runPreloadBundle(combinedPreloadPath, {
      protocol: 'file:',
      search: '?window=floating',
      isMainFrame: true,
    });
    expect(combinedFloatBridge.watch).toBeDefined();
    expect(combinedFloatBridge.agentMaterial).toBeUndefined();

    // Only the two W31 main-window preloads receive a payload-free notification.
    expect(rendererNotifications.listenerCount(MATERIAL_IPC_CHANNELS.REVOKE)).toBe(2);
    rendererNotifications.emit(MATERIAL_IPC_CHANNELS.REVOKE, { sender: 'host' });
    expect(dispatchEvent).toHaveBeenCalledTimes(2);
    expect(dispatchEvent.mock.calls[0]).toEqual([expect.objectContaining({ type: 'w31-materials-revoked' })]);

    // 3. desktop.build.mjs rejects J4_BUILD_ENABLED=true + W31_LOCAL_FILES_BUILD=true
    let mutualExclusionFailed = false;
    try {
      execFileSync(process.execPath, ['desktop.build.mjs'], {
        cwd: FRONTEND_DIR,
        env: { ...process.env, J4_BUILD_ENABLED: 'true', W31_LOCAL_FILES_BUILD: 'true' },
        stdio: 'pipe',
      });
    } catch {
      mutualExclusionFailed = true;
    }
    expect(mutualExclusionFailed).toBe(true);

    // 4. Execute compiled w31Main.js with mocked Electron to verify window preloads + powerMonitor + lifecycle revocations
    const ipcHandlers = new Map<string, (...args: unknown[]) => unknown>();
    const appEmitter = new EventEmitter();
    const powerMonitorEmitter = new EventEmitter();
    const createdWindows: Array<{ options: Record<string, unknown>; win: EventEmitter & Record<string, unknown> }> = [];
    let readyCallback: (() => Promise<void>) | null = null;

    class MockBrowserWindow extends EventEmitter {
      webContents = Object.assign(new EventEmitter(), {
        mainFrame: { url: pathToFileURL(path.resolve(outDir, '..', 'dist', 'index.html')).href },
        getURL: () => pathToFileURL(path.resolve(outDir, '..', 'dist', 'index.html')).href,
        setWindowOpenHandler: vi.fn(),
        toggleDevTools: vi.fn(),
        send: vi.fn(),
      });
      destroyed = false;
      visible = true;
      focused = true;
      constructor(options: Record<string, unknown>) {
        super();
        createdWindows.push({ options, win: this as unknown as EventEmitter & Record<string, unknown> });
      }
      setMenuBarVisibility() {}
      setAlwaysOnTop() {}
      setOpacity() {}
      setContentProtection() {}
      loadFile() { return Promise.resolve(); }
      loadURL() { return Promise.resolve(); }
      show() { this.visible = true; }
      hide() { this.visible = false; this.emit('hide'); }
      focus() { this.focused = true; }
      isMinimized() { return false; }
      isMaximized() { return false; }
      isVisible() { return this.visible; }
      isFocused() { return this.focused; }
      isDestroyed() { return this.destroyed; }
      destroy() { this.destroyed = true; this.emit('closed'); }
      close() { this.destroyed = true; this.emit('closed'); }
      getBounds() { return { x: 0, y: 0, width: 1240, height: 820 }; }
      static getAllWindows() { return []; }
    }

    const mockDir = makeTempDir('mc-w31-user-');
    const mockFile = path.join(mockDir, 'valid_main_test.ts');
    fs.writeFileSync(mockFile, 'export const ORDER_TIMEOUT_MINUTES = 30;\n', 'utf8');

    const mockElectron = {
      app: Object.assign(appEmitter, {
        commandLine: { appendSwitch: vi.fn() },
        setAppUserModelId: vi.fn(),
        setName: vi.fn(),
        setPath: vi.fn(),
        isPackaged: false,
        isReady: () => true,
        requestSingleInstanceLock: () => true,
        getPath: () => mockDir,
        getVersion: () => '1.15.3',
        quit: vi.fn(),
        whenReady: () => ({
          then: (cb: () => Promise<void>) => {
            readyCallback = cb;
          },
        }),
      }),
      BrowserWindow: MockBrowserWindow,
      dialog: {
        showOpenDialog: vi.fn(async () => ({ canceled: false, filePaths: [mockFile] })),
        showSaveDialog: vi.fn(),
        showMessageBox: vi.fn(async () => ({ response: 0 })),
        showMessageBoxSync: vi.fn(() => 0),
        showErrorBox: vi.fn(),
      },
      globalShortcut: { unregisterAll: vi.fn(), register: vi.fn(() => true), isRegistered: vi.fn(() => false) },
      ipcMain: {
        handle: (channel: string, handler: (...args: unknown[]) => unknown) => {
          ipcHandlers.set(channel, handler);
        },
        on: vi.fn(),
        removeHandler: vi.fn(),
      },
      Menu: { setApplicationMenu: vi.fn(), buildFromTemplate: vi.fn(() => ({ popup: vi.fn() })) },
      nativeImage: { createFromPath: vi.fn(() => ({})), createEmpty: vi.fn(() => ({})) },
      nativeTheme: { shouldUseDarkColors: false },
      Notification: class { static isSupported() { return false; } show() {} on() {} },
      powerMonitor: powerMonitorEmitter,
      safeStorage: { isEncryptionAvailable: () => false },
      screen: { getAllDisplays: () => [{ workArea: { x: 0, y: 0, width: 1920, height: 1080 } }] },
      session: { defaultSession: {} },
      shell: { openPath: vi.fn(), openExternal: vi.fn() },
      Tray: class extends EventEmitter { setToolTip() {} setContextMenu() {} destroy() {} isDestroyed() { return false; } },
    };

    const req = createRequire(import.meta.url);
    const updaterPath = req.resolve('electron-updater');
    const origUpdater = req.cache[updaterPath];
    req.cache[updaterPath] = {
      id: updaterPath,
      filename: updaterPath,
      exports: { autoUpdater: { on: vi.fn(), removeListener: vi.fn(), checkForUpdates: vi.fn() } },
      loaded: true,
    } as NodeJS.Module;

    try {
      const mainCode = fs.readFileSync(w31MainPath, 'utf8');
      const compiledFn = new Function('require', 'exports', 'module', '__dirname', '__filename', mainCode);
      const fakeModule = { exports: {} as Record<string, unknown> };
      const origEnv = { ...process.env };
      process.env.MC_DATA_DIR = mockDir;
      process.env.MC_DISABLE_SPLASH = 'true';
      process.env.MC_BACKEND_URL = 'http://127.0.0.1:59999';
      process.env.MC_AUTH_TOKEN = 'test-token';
      try {
        compiledFn(
          (id: string) => (id === 'electron' ? mockElectron : req(id)),
          fakeModule.exports,
          fakeModule,
          outDir,
          w31MainPath,
        );
        expect(readyCallback).not.toBeNull();
        await readyCallback!();

        // Check main window loaded w31MaterialPreload.js, floating window NEVER loads w31MaterialPreload.js
        const mainEntry = createdWindows.find((w) =>
          String((w.options.webPreferences as Record<string, unknown>)?.preload ?? '').endsWith('w31MaterialPreload.js'),
        );
        expect(mainEntry).toBeDefined();

        const toggleFloating = ipcHandlers.get('copilot:toggle-floating-window');
        expect(toggleFloating).toBeTypeOf('function');
        await toggleFloating!({});
        const floatEntry = createdWindows.find((w) => w.options.title === 'Meeting Copilot — 悬浮窗');
        expect(floatEntry).toBeDefined();
        const floatPreload = String((floatEntry!.options.webPreferences as Record<string, unknown>).preload);
        expect(floatPreload.endsWith('preload.js')).toBe(true);
        expect(floatPreload).not.toContain('w31MaterialPreload.js');

        // powerMonitor listeners registered in app.whenReady()
        expect(powerMonitorEmitter.listenerCount('lock-screen')).toBe(1);
        expect(powerMonitorEmitter.listenerCount('suspend')).toBe(1);

        // Exercise live IPC through w31Main.js + powerMonitor lock-screen & suspend & window hide/nav/will-quit
        const pickH = ipcHandlers.get(MATERIAL_IPC_CHANNELS.PICK)!;
        const authH = ipcHandlers.get(MATERIAL_IPC_CHANNELS.AUTHORIZE)!;
        const matchH = ipcHandlers.get(MATERIAL_IPC_CHANNELS.MATCH)!;
        const mainWin = mainEntry!.win as unknown as MaterialWindowLike & EventEmitter;
        const mainEv = makeEvent(mainWin);

        const authorizeNewGrant = async () => {
          const p = (await pickH(mainEv, { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' })) as {
            ok: true;
            pickToken: string;
            files: Array<{ previewId: string }>;
          };
          expect(p.ok).toBe(true);
          const a = (await authH(mainEv, {
            pickToken: p.pickToken,
            scopeSnapshot: SCOPE_SNAPSHOT,
            approvedPreviewIds: [p.files[0].previewId],
          })) as { ok: true; grantId: string };
          expect(a.ok).toBe(true);
          return a.grantId;
        };

        for (const trigger of [
          () => powerMonitorEmitter.emit('lock-screen'),
          () => powerMonitorEmitter.emit('suspend'),
          () => mainWin.emit('hide'),
          () => (mainWin.webContents as unknown as EventEmitter).emit('did-start-navigation', {}, MAIN_URL, false, true),
          () => (mainWin.webContents as unknown as EventEmitter).emit('will-navigate', {}),
          () => (mainWin.webContents as unknown as EventEmitter).emit('render-process-gone'),
        ]) {
          const gid = await authorizeNewGrant();
          trigger();
          expect(
            await matchH(mainEv, {
              grantId: gid,
              scopeSnapshot: SCOPE_SNAPSHOT,
              categories: ['timeout_constant'],
            }),
          ).toEqual({ ok: false, code: 'revoked' });
        }

        const hostSend = (mainWin.webContents as unknown as MockBrowserWindow['webContents']).send;
        const notifications = hostSend.mock.calls.filter(([ch]) => ch === MATERIAL_IPC_CHANNELS.REVOKE);
        expect(notifications).toEqual(Array.from({ length: 5 }, () => [MATERIAL_IPC_CHANNELS.REVOKE]));

        // A native picker can finish after Windows locks or suspends. Even if
        // its dialog succeeds, no fresh preview or authorization may survive.
        for (const event of ['lock-screen', 'suspend']) {
          const pending = pickH(mainEv, { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' });
          powerMonitorEmitter.emit(event);
          expect(await pending).toEqual({ ok: false, code: 'revoked' });
        }

        // Window closed revokes grant AND clears mainWindow; re-activating cannot revive old grantId
        const gidBeforeClose = await authorizeNewGrant();
        mainWin.emit('closed');
        expect(
          await matchH(mainEv, {
            grantId: gidBeforeClose,
            scopeSnapshot: SCOPE_SNAPSHOT,
            categories: ['timeout_constant'],
          }),
        ).toEqual({ ok: false, code: 'invalid' });
        appEmitter.emit('activate');
        const reactivatedWin = createdWindows[createdWindows.length - 1]!.win as unknown as MaterialWindowLike;
        expect(
          await matchH(makeEvent(reactivatedWin), {
            grantId: gidBeforeClose,
            scopeSnapshot: SCOPE_SNAPSHOT,
            categories: ['timeout_constant'],
          }),
        ).toEqual({ ok: false, code: 'revoked' });

        // will-quit unbinds powerMonitor & revokes active grant
        const gidBeforeQuit = await (async () => {
          const ev = makeEvent(reactivatedWin);
          const p = (await pickH(ev, { scopeSnapshot: SCOPE_SNAPSHOT, purpose: 'impact_check' })) as {
            ok: true;
            pickToken: string;
            files: Array<{ previewId: string }>;
          };
          expect(p.ok).toBe(true);
          const a = (await authH(ev, {
            pickToken: p.pickToken,
            scopeSnapshot: SCOPE_SNAPSHOT,
            approvedPreviewIds: [p.files[0].previewId],
          })) as { ok: true; grantId: string };
          expect(a.ok).toBe(true);
          return a.grantId;
        })();
        appEmitter.emit('will-quit');
        expect(powerMonitorEmitter.listenerCount('lock-screen')).toBe(0);
        expect(powerMonitorEmitter.listenerCount('suspend')).toBe(0);
        expect(
          await matchH(makeEvent(reactivatedWin), {
            grantId: gidBeforeQuit,
            scopeSnapshot: SCOPE_SNAPSHOT,
            categories: ['timeout_constant'],
          }),
        ).toEqual({ ok: false, code: 'revoked' });

        // L-R2-1: combined W28 + W31 main.ts keeps floating window on w28WatchPreload.js while main gets w31MaterialPreload.js
        const combinedMainPath = path.join(outDir, 'w31CombinedMain.js');
        buildSync({
          entryPoints: [path.join(FRONTEND_DIR, 'electron/main.ts')],
          outfile: combinedMainPath,
          platform: 'node',
          format: 'cjs',
          bundle: true,
          target: 'node20',
          external: ['electron', 'electron-updater'],
          define: { J4_BUILD_ENABLED: 'false', W28_WATCH_RELAY_BUILD: 'true', W31_LOCAL_FILES_BUILD: 'true' },
          minifySyntax: true,
        });
        const combinedCode = fs.readFileSync(combinedMainPath, 'utf8');
        expect(combinedCode).toContain('w31MaterialPreload.js');
        expect(combinedCode).toContain('w28WatchPreload.js');
        const combinedWindowPreloads: string[] = [];
        class CombinedWindow extends MockBrowserWindow {
          constructor(options: Record<string, unknown>) {
            super(options);
            combinedWindowPreloads.push(String((options.webPreferences as Record<string, unknown>)?.preload ?? ''));
          }
        }
        const combinedIpc = new Map<string, (...args: unknown[]) => unknown>();
        let combinedReady: (() => Promise<void>) | null = null;
        const combinedPowerMonitor = new EventEmitter();
        const combinedElectron = {
          ...mockElectron,
          powerMonitor: combinedPowerMonitor,
          app: Object.assign(new EventEmitter(), {
            commandLine: { appendSwitch: vi.fn() },
            setAppUserModelId: vi.fn(),
            setName: vi.fn(),
            setPath: vi.fn(),
            isPackaged: false,
            isReady: () => true,
            requestSingleInstanceLock: () => true,
            getPath: () => mockDir,
            getVersion: () => '1.15.3',
            quit: vi.fn(),
            whenReady: () => ({
              then: (cb: () => Promise<void>) => {
                combinedReady = cb;
              },
            }),
          }),
          BrowserWindow: CombinedWindow,
          ipcMain: {
            handle: (channel: string, handler: (...args: unknown[]) => unknown) => {
              combinedIpc.set(channel, handler);
            },
            on: vi.fn(),
            removeHandler: vi.fn(),
          },
        };
        const combinedFn = new Function('require', 'exports', 'module', '__dirname', '__filename', combinedCode);
        const combinedMod = { exports: {} as Record<string, unknown> };
        combinedFn(
          (id: string) => (id === 'electron' ? combinedElectron : req(id)),
          combinedMod.exports,
          combinedMod,
          outDir,
          combinedMainPath,
        );
        await combinedReady!();
        await combinedIpc.get('copilot:toggle-floating-window')!({});
        expect(combinedWindowPreloads.some((p) => p.endsWith('w31MaterialPreload.js'))).toBe(true);
        expect(combinedWindowPreloads.some((p) => p.endsWith('w28WatchPreload.js'))).toBe(true);
        expect(combinedWindowPreloads.filter((p) => p.endsWith('w31MaterialPreload.js'))).toHaveLength(1);
        expect(combinedPowerMonitor.listenerCount('lock-screen')).toBe(1);
        combinedElectron.app.emit('will-quit');
        expect(combinedPowerMonitor.listenerCount('lock-screen')).toBe(0);
      } finally {
        process.env = origEnv;
      }
    } finally {
      if (origUpdater) req.cache[updaterPath] = origUpdater;
      else delete req.cache[updaterPath];
    }
  });
});
