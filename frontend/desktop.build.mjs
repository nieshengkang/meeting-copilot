// The normal preload stays unprivileged. Electron sandbox preloads cannot
// import local runtime modules, so inject the bridge only in the opt-in file.
import { copyFile, readFile, rm } from 'node:fs/promises';
import { build } from 'esbuild';

const W28_WATCH_RELAY_ENABLED = process.env.W28_WATCH_RELAY_BUILD === 'true';
const W31_LOCAL_FILES_ENABLED = process.env.W31_LOCAL_FILES_BUILD === 'true';
const J4_BUILD_FLAG = process.env.J4_BUILD_ENABLED === 'true';
if (W28_WATCH_RELAY_ENABLED && J4_BUILD_FLAG) {
  throw Error('W28_WATCH_RELAY_BUILD=true is mutually exclusive with J4_BUILD_ENABLED=true');
}
if (W31_LOCAL_FILES_ENABLED && J4_BUILD_FLAG) {
  throw Error('W31_LOCAL_FILES_BUILD=true is mutually exclusive with J4_BUILD_ENABLED=true');
}

const common = {
  platform: 'node', format: 'cjs', bundle: true, target: 'node20', external: ['electron'],
};
await build({
  ...common, entryPoints: ['electron/preload.ts'], outdir: 'dist-electron',
  define: { J4_BUILD_ENABLED: 'false', W28_WATCH_RELAY_BUILD: 'false', W31_LOCAL_FILES_BUILD: 'false' },
  minifySyntax: true,
});
await build({
  ...common, entryPoints: ['electron/preload.ts'], outfile: 'dist-electron/decisionMemoryPreload.js',
  define: { J4_BUILD_ENABLED: 'true', W28_WATCH_RELAY_BUILD: 'false', W31_LOCAL_FILES_BUILD: 'false' },
  inject: ['./electron/decisionMemoryBridge.ts'],
});
// Revalidation uses the same evidence rules as the renderer. There is no
// src/ directory in app.asar, so bundle these rules into the trusted side.
await build({
  ...common, entryPoints: ['electron/decisionMemoryWire.ts'], outdir: 'dist-electron',
});
await copyFile('electron/decisionMemoryDialog.html', 'dist-electron/decisionMemoryDialog.html');

const REQUIRED_W28_CHANNELS = [
  'w28:watch-bind',
  'w28:watch-join',
  'w28:watch-publish',
  'w28:watch-intent',
  'w28:watch-clear',
  'w28:watch-event',
];

const REQUIRED_W31_CHANNELS = [
  'w31:material-pick',
  'w31:material-authorize',
  'w31:material-match',
  'w31:material-revoke',
];

// Never ship raw tsc-emitted helper bridge/material files in dist-electron.
for (const rawHelper of [
  'dist-electron/w28WatchBridge.js',
  'dist-electron/w28WatchBridge.js.map',
  'dist-electron/agentMaterial.js',
  'dist-electron/agentMaterial.js.map',
  'dist-electron/w31MaterialBridge.js',
  'dist-electron/w31MaterialBridge.js.map',
]) {
  await rm(rawHelper, { force: true });
}

if (W28_WATCH_RELAY_ENABLED) {
  await build({
    ...common,
    entryPoints: ['electron/preload.ts'],
    outfile: 'dist-electron/w28WatchPreload.js',
    define: { J4_BUILD_ENABLED: 'false', W28_WATCH_RELAY_BUILD: 'true', W31_LOCAL_FILES_BUILD: 'false' },
    inject: ['./electron/w28WatchBridge.ts'],
    minifySyntax: true,
    treeShaking: true,
  });
  const relayJs = await readFile('dist-electron/w28WatchPreload.js', 'utf8');
  if (/require\((?!['"]electron['"])/.test(relayJs)) {
    throw Error('Unexpected non-electron require() in w28WatchPreload.js');
  }
  if (/decisionMemory|X-MC-J4-Capability|J4\/1 /.test(relayJs)) {
    throw Error('Unexpected J4 reference in w28WatchPreload.js');
  }
  if (/w31:material-/.test(relayJs)) {
    throw Error('Unexpected W31 material channel in w28WatchPreload.js');
  }
  if (!relayJs.includes('copilotBridge')) {
    throw Error('w28WatchPreload.js must expose copilotBridge');
  }
  for (const ch of REQUIRED_W28_CHANNELS) {
    if (!relayJs.includes(ch)) {
      throw Error('w28WatchPreload.js missing required channel: ' + ch);
    }
  }

  if (!W31_LOCAL_FILES_ENABLED) {
    await build({
      ...common,
      external: ['electron', 'electron-updater'],
      entryPoints: ['electron/main.ts'],
      outfile: 'dist-electron/w28Main.js',
      define: { W28_WATCH_RELAY_BUILD: 'true', J4_BUILD_ENABLED: 'false', W31_LOCAL_FILES_BUILD: 'false' },
      minifySyntax: true,
    });
    const relayMainJs = await readFile('dist-electron/w28Main.js', 'utf8');
    if (!relayMainJs.includes('w28WatchPreload.js')) {
      throw Error('w28Main.js must wire w28WatchPreload.js');
    }
    if (/w31:material-/.test(relayMainJs)) {
      throw Error('Unexpected W31 material channel in w28Main.js');
    }
    for (const ch of REQUIRED_W28_CHANNELS) {
      if (!relayMainJs.includes(ch)) {
        throw Error('w28Main.js missing required channel: ' + ch);
      }
    }
  } else {
    // L-R2-1: when W28 + W31 are both active, main uses w31Main.js while floating uses w28WatchPreload.js;
    // scrub stale w28Main.js* so only one main bundle exists for the combined build.
    await rm('dist-electron/w28Main.js', { force: true });
    await rm('dist-electron/w28Main.js.map', { force: true });
  }
} else {
  // Always scrub candidate preload/main artifacts left over from tsc or a prior opt-in build.
  for (const leftover of [
    'dist-electron/w28WatchPreload.js',
    'dist-electron/w28WatchPreload.js.map',
    'dist-electron/w28Main.js',
    'dist-electron/w28Main.js.map',
  ]) {
    await rm(leftover, { force: true });
  }
}

if (W31_LOCAL_FILES_ENABLED) {
  const w28Flag = W28_WATCH_RELAY_ENABLED ? 'true' : 'false';
  const w31PreloadInject = W28_WATCH_RELAY_ENABLED
    ? ['./electron/w28WatchBridge.ts', './electron/w31MaterialBridge.ts']
    : ['./electron/w31MaterialBridge.ts'];
  await build({
    ...common,
    entryPoints: ['electron/preload.ts'],
    outfile: 'dist-electron/w31MaterialPreload.js',
    define: { J4_BUILD_ENABLED: 'false', W28_WATCH_RELAY_BUILD: w28Flag, W31_LOCAL_FILES_BUILD: 'true' },
    inject: w31PreloadInject,
    minifySyntax: true,
    treeShaking: true,
  });
  await build({
    ...common,
    external: ['electron', 'electron-updater'],
    entryPoints: ['electron/main.ts'],
    outfile: 'dist-electron/w31Main.js',
    define: { J4_BUILD_ENABLED: 'false', W28_WATCH_RELAY_BUILD: w28Flag, W31_LOCAL_FILES_BUILD: 'true' },
    minifySyntax: true,
  });

  const materialPreloadJs = await readFile('dist-electron/w31MaterialPreload.js', 'utf8');
  if (/require\((?!['"]electron['"])/.test(materialPreloadJs)) {
    throw Error('Unexpected non-electron require() in w31MaterialPreload.js');
  }
  if (/decisionMemory|X-MC-J4-Capability|J4\/1 /.test(materialPreloadJs)) {
    throw Error('Unexpected J4 reference in w31MaterialPreload.js');
  }
  if (!materialPreloadJs.includes('copilotBridge')) {
    throw Error('w31MaterialPreload.js must expose copilotBridge');
  }
  for (const ch of REQUIRED_W31_CHANNELS) {
    if (!materialPreloadJs.includes(ch)) {
      throw Error('w31MaterialPreload.js missing required channel: ' + ch);
    }
  }
  if (W28_WATCH_RELAY_ENABLED) {
    for (const ch of REQUIRED_W28_CHANNELS) {
      if (!materialPreloadJs.includes(ch)) {
        throw Error('w31MaterialPreload.js missing required W28 channel: ' + ch);
      }
    }
  } else if (/w28:watch-/.test(materialPreloadJs)) {
    throw Error('Unexpected W28 watch channel in W31-only w31MaterialPreload.js');
  }

  const materialMainJs = await readFile('dist-electron/w31Main.js', 'utf8');
  if (!materialMainJs.includes('w31MaterialPreload.js')) {
    throw Error('w31Main.js must wire w31MaterialPreload.js');
  }
  for (const ch of REQUIRED_W31_CHANNELS) {
    if (!materialMainJs.includes(ch)) {
      throw Error('w31Main.js missing required channel: ' + ch);
    }
  }
  if (W28_WATCH_RELAY_ENABLED) {
    if (!materialMainJs.includes('w28WatchPreload.js')) {
      throw Error('Combined w31Main.js must preserve w28WatchPreload.js for floating window');
    }
    for (const ch of REQUIRED_W28_CHANNELS) {
      if (!materialMainJs.includes(ch)) {
        throw Error('Combined w31Main.js missing required W28 channel: ' + ch);
      }
    }
  } else if (/w28:watch-/.test(materialMainJs)) {
    throw Error('Unexpected W28 watch channel in W31-only w31Main.js');
  }
} else {
  for (const leftover of [
    'dist-electron/w31MaterialPreload.js',
    'dist-electron/w31MaterialPreload.js.map',
    'dist-electron/w31Main.js',
    'dist-electron/w31Main.js.map',
  ]) {
    await rm(leftover, { force: true });
  }
}

for (const name of ['preload', 'decisionMemoryPreload', 'decisionMemoryDialogPreload']) {
  const js = await readFile('dist-electron/' + name + '.js', 'utf8');
  if (/require\((?!['"]electron['"])|X-MC-J4-Capability|J4\/1 /.test(js)
    || (name === 'preload' && js.includes('decisionMemory'))
    || /w28:watch-|__W28_AGENT_BUILD__\s*[:=]\s*true|W28_AGENT_BUILD\s*=\s*true/.test(js)
    || /w31:material-|__W31_LOCAL_FILES_BUILD__\s*[:=]\s*true|W31_LOCAL_FILES_BUILD\s*=\s*true/.test(js)) {
    throw Error('Unexpected sandbox dependency or capability in ' + name);
  }
}
try {
  const mainJs = await readFile('dist-electron/main.js', 'utf8');
  if (/w28:watch-|__W28_AGENT_BUILD__\s*[:=]\s*true|W28_AGENT_BUILD\s*=\s*true/.test(mainJs)
    || /w31:material-|__W31_LOCAL_FILES_BUILD__\s*[:=]\s*true|W31_LOCAL_FILES_BUILD\s*=\s*true/.test(mainJs)) {
    throw Error('Unexpected Wave 28/31 capability in main.js');
  }
} catch (err) {
  if (!err || typeof err !== 'object' || err.code !== 'ENOENT') throw err;
}
