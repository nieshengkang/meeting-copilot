#!/usr/bin/env node
/**
 * Wave 28 watch relay isolation & optional real Electron multi-window E2E script (M28-FE-004 / M5 / W28-10-06).
 *
 * Modes:
 * - Default (no flags): static channel/source/bundle isolation check + asserts ordinary build omits `w28WatchPreload.js`.
 * - `--electron-e2e`: builds opt-in `W28_WATCH_RELAY_BUILD=true` preload bundle, runs 3 real sandboxed
 *   Electron BrowserWindows via `e2e/w28_watch_electron_main.cjs`, then restores the ordinary build in `finally`.
 */

'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const ROOT = path.resolve(__dirname, '..');
const FRONTEND_DIR = path.join(ROOT, 'frontend');
const DIST_ELECTRON = path.join(FRONTEND_DIR, 'dist-electron');
const CANDIDATE_PRELOAD = path.join(DIST_ELECTRON, 'w28WatchPreload.js');
const CANDIDATE_MAIN = path.join(DIST_ELECTRON, 'w28Main.js');
const ELECTRON_MAIN_TEST = path.join(__dirname, 'w28_watch_electron_main.cjs');

const FORBIDDEN_RE = /w28:watch-|__W28_AGENT_BUILD__\s*[:=]\s*true|W28_AGENT_BUILD\s*=\s*true/;
const REQUIRED_CHANNELS = [
  'w28:watch-bind',
  'w28:watch-join',
  'w28:watch-publish',
  'w28:watch-intent',
  'w28:watch-clear',
  'w28:watch-event',
];

function fail(msg) {
  console.error(`[FAIL] ${msg}`);
  process.exit(1);
}

function checkStaticIsolation({ expectCandidatePreload }) {
  // 1. Verify watchRelay.ts holds all 6 channel literals
  const relaySrcPath = path.join(FRONTEND_DIR, 'electron', 'watchRelay.ts');
  if (!fs.existsSync(relaySrcPath)) fail('Missing frontend/electron/watchRelay.ts');
  const relaySrc = fs.readFileSync(relaySrcPath, 'utf8');
  for (const ch of REQUIRED_CHANNELS) {
    if (!relaySrc.includes(ch)) fail(`watchRelay.ts missing required channel literal: ${ch}`);
  }

  // 2. Verify ordinary & J4 electron entry files do not hardcode relay channel names
  for (const rel of ['frontend/electron/main.ts', 'frontend/electron/preload.ts', 'frontend/electron/types.ts', 'frontend/src/types/bridge.ts']) {
    const src = fs.readFileSync(path.join(ROOT, rel), 'utf8');
    if (FORBIDDEN_RE.test(src)) fail(`Forbidden literal found in ${rel}`);
  }

  // 3. Verify built dist-electron ordinary/J4 bundles if present
  let checkedBundles = 0;
  for (const name of ['preload.js', 'decisionMemoryPreload.js', 'decisionMemoryDialogPreload.js', 'main.js']) {
    const p = path.join(DIST_ELECTRON, name);
    if (!fs.existsSync(p)) continue;
    const content = fs.readFileSync(p, 'utf8');
    if (FORBIDDEN_RE.test(content)) fail(`Forbidden relay string leaked into dist-electron/${name}`);
    checkedBundles += 1;
  }

  // 4. Verify candidate preload & main presence/absence matches mode
  const hasCandidate = fs.existsSync(CANDIDATE_PRELOAD);
  const hasCandidateMain = fs.existsSync(CANDIDATE_MAIN);
  if (expectCandidatePreload) {
    if (!hasCandidate) fail('Missing dist-electron/w28WatchPreload.js in W28_WATCH_RELAY_BUILD=true mode');
    if (!hasCandidateMain) fail('Missing dist-electron/w28Main.js in W28_WATCH_RELAY_BUILD=true mode');
    const content = fs.readFileSync(CANDIDATE_PRELOAD, 'utf8');
    if (!content.includes('copilotBridge')) fail('w28WatchPreload.js must expose copilotBridge');
    for (const ch of REQUIRED_CHANNELS) {
      if (!content.includes(ch)) fail(`w28WatchPreload.js missing channel literal: ${ch}`);
    }
    if (/require\((?!['"]electron['"])/.test(content)) {
      fail('w28WatchPreload.js contains unexpected non-electron require()');
    }
    const mainContent = fs.readFileSync(CANDIDATE_MAIN, 'utf8');
    if (!mainContent.includes('w28WatchPreload.js')) fail('w28Main.js must wire w28WatchPreload.js');
    for (const ch of REQUIRED_CHANNELS) {
      if (!mainContent.includes(ch)) fail(`w28Main.js missing channel literal: ${ch}`);
    }
  } else {
    if (hasCandidate) fail('Ordinary dist-electron must not contain candidate w28WatchPreload.js');
    if (hasCandidateMain) fail('Ordinary dist-electron must not contain candidate w28Main.js');
  }

  return checkedBundles;
}

function resolveElectronBin() {
  const winBin = path.join(FRONTEND_DIR, 'node_modules', '.bin', 'electron.cmd');
  const posixBin = path.join(FRONTEND_DIR, 'node_modules', '.bin', 'electron');
  if (process.platform === 'win32' && fs.existsSync(winBin)) return winBin;
  if (fs.existsSync(posixBin)) return posixBin;
  fail('Electron binary not found in frontend/node_modules/.bin');
}

function runDesktopBuild(envOverrides) {
  const env = { ...process.env, ...envOverrides };
  const res = spawnSync(process.execPath, ['desktop.build.mjs'], {
    cwd: FRONTEND_DIR,
    env,
    stdio: 'inherit',
  });
  if (res.status !== 0) {
    throw new Error(`desktop.build.mjs failed with exit code ${res.status}`);
  }
}

function runElectronE2E() {
  let e2eResult = null;
  let caughtErr = null;
  try {
    runDesktopBuild({ W28_WATCH_RELAY_BUILD: 'true' });
    const checkedBundles = checkStaticIsolation({ expectCandidatePreload: true });
    const electronBin = resolveElectronBin();
    const res = spawnSync(electronBin, [ELECTRON_MAIN_TEST], {
      cwd: ROOT,
      encoding: 'utf8',
      shell: process.platform === 'win32',
      timeout: 40_000,
    });
    if (res.stderr) process.stderr.write(res.stderr);
    if (res.status !== 0) {
      throw new Error(`Electron E2E failed with exit code ${res.status}: ${res.stdout || ''}`);
    }
    const lines = (res.stdout || '').trim().split(/\r?\n/).filter(Boolean);
    const jsonLine = lines.reverse().find((l) => l.trim().startsWith('{'));
    if (!jsonLine) throw new Error(`Missing JSON summary from Electron E2E stdout: ${res.stdout}`);
    e2eResult = JSON.parse(jsonLine);
    if (!e2eResult || e2eResult.ok !== true) {
      throw new Error(`Electron E2E returned non-ok result: ${jsonLine}`);
    }
    const reportIdx = process.argv.indexOf('--report');
    if (reportIdx !== -1 && process.argv[reportIdx + 1]) {
      const reportPath = path.resolve(process.argv[reportIdx + 1]);
      fs.mkdirSync(path.dirname(reportPath), { recursive: true });
      fs.writeFileSync(reportPath, JSON.stringify(e2eResult, null, 2) + '\n', 'utf8');
    }
    console.log(`[PASS] w28_watch_windows --electron-e2e: case=${e2eResult.case_id}, bridge=${e2eResult.bridge_namespace}, bundles_checked=${checkedBundles}`);
  } catch (err) {
    caughtErr = err;
  } finally {
    // Always restore ordinary build so candidate preload never lingers.
    try {
      const cleanEnv = { ...process.env };
      delete cleanEnv.W28_WATCH_RELAY_BUILD;
      const res = spawnSync(process.execPath, ['desktop.build.mjs'], {
        cwd: FRONTEND_DIR,
        env: cleanEnv,
        stdio: 'inherit',
      });
      if (res.status !== 0) {
        console.error(`[FAIL] Failed to restore ordinary desktop.build.mjs (exit ${res.status})`);
        if (!caughtErr) caughtErr = new Error('Ordinary desktop.build.mjs restore failed');
      } else {
        checkStaticIsolation({ expectCandidatePreload: false });
      }
    } catch (restoreErr) {
      if (!caughtErr) caughtErr = restoreErr;
    }
  }
  if (caughtErr) fail(String(caughtErr.message || caughtErr));
}

if (process.argv.includes('--electron-e2e')) {
  runElectronE2E();
} else {
  const checkedBundles = checkStaticIsolation({ expectCandidatePreload: false });
  console.log(`[PASS] w28_watch_windows: channels=${REQUIRED_CHANNELS.length}/6, bundles_checked=${checkedBundles}, candidate_preload_absent=true`);
}
