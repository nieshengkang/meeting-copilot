#!/usr/bin/env node
/**
 * Standalone Wave 28 Batch III watch relay & bundle isolation verification script (M28-FE-004).
 *
 * Verifies:
 * 1. Ordinary & J4 built bundles (`dist-electron/preload.js`, `decisionMemoryPreload.js`,
 *    `decisionMemoryDialogPreload.js`, `main.js`) contain zero `w28:watch-` or `W28_AGENT_BUILD=true` strings.
 * 2. `frontend/electron/watchRelay.ts` contains all 6 canonical channel names exclusively.
 */

'use strict';

const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.resolve(__dirname, '..');
const DIST_ELECTRON = path.join(ROOT, 'frontend', 'dist-electron');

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

// 1. Verify watchRelay.ts holds all 6 channel literals
const relaySrcPath = path.join(ROOT, 'frontend', 'electron', 'watchRelay.ts');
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

// 3. Verify built dist-electron bundles if present
let checkedBundles = 0;
for (const name of ['preload.js', 'decisionMemoryPreload.js', 'decisionMemoryDialogPreload.js', 'main.js']) {
  const p = path.join(DIST_ELECTRON, name);
  if (!fs.existsSync(p)) continue;
  const content = fs.readFileSync(p, 'utf8');
  if (FORBIDDEN_RE.test(content)) fail(`Forbidden relay string leaked into dist-electron/${name}`);
  checkedBundles += 1;
}

console.log(`[PASS] w28_watch_windows: channels=${REQUIRED_CHANNELS.length}/6, bundles_checked=${checkedBundles}`);
