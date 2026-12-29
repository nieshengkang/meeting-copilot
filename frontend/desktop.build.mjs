// The normal preload stays unprivileged. Electron sandbox preloads cannot
// import local runtime modules, so inject the bridge only in the opt-in file.
import { copyFile, readFile, rm } from 'node:fs/promises';
import { build } from 'esbuild';

const W28_WATCH_RELAY_ENABLED = process.env.W28_WATCH_RELAY_BUILD === 'true';
const J4_BUILD_FLAG = process.env.J4_BUILD_ENABLED === 'true';
if (W28_WATCH_RELAY_ENABLED && J4_BUILD_FLAG) {
  throw Error('W28_WATCH_RELAY_BUILD=true is mutually exclusive with J4_BUILD_ENABLED=true');
}

const common = {
  platform: 'node', format: 'cjs', bundle: true, target: 'node20', external: ['electron'],
};
await build({
  ...common, entryPoints: ['electron/preload.ts'], outdir: 'dist-electron',
  define: { J4_BUILD_ENABLED: 'false' }, minifySyntax: true,
});
await build({
  ...common, entryPoints: ['electron/preload.ts'], outfile: 'dist-electron/decisionMemoryPreload.js',
  define: { J4_BUILD_ENABLED: 'true' }, inject: ['./electron/decisionMemoryBridge.ts'],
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

if (W28_WATCH_RELAY_ENABLED) {
  await build({
    ...common,
    entryPoints: ['electron/w28WatchPreload.ts'],
    outfile: 'dist-electron/w28WatchPreload.js',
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
  for (const ch of REQUIRED_W28_CHANNELS) {
    if (!relayJs.includes(ch)) {
      throw Error('w28WatchPreload.js missing required channel: ' + ch);
    }
  }
} else {
  // Always scrub candidate preload artifacts left over from tsc or a prior opt-in build.
  await rm('dist-electron/w28WatchPreload.js', { force: true });
  await rm('dist-electron/w28WatchPreload.js.map', { force: true });
}

for (const name of ['preload', 'decisionMemoryPreload', 'decisionMemoryDialogPreload']) {
  const js = await readFile('dist-electron/' + name + '.js', 'utf8');
  if (/require\((?!['"]electron['"])|X-MC-J4-Capability|J4\/1 /.test(js)
    || (name === 'preload' && js.includes('decisionMemory'))
    || /w28:watch-|__W28_AGENT_BUILD__\s*[:=]\s*true|W28_AGENT_BUILD\s*=\s*true/.test(js)) {
    throw Error('Unexpected sandbox dependency or capability in ' + name);
  }
}
try {
  const mainJs = await readFile('dist-electron/main.js', 'utf8');
  if (/w28:watch-|__W28_AGENT_BUILD__\s*[:=]\s*true|W28_AGENT_BUILD\s*=\s*true/.test(mainJs)) {
    throw Error('Unexpected Wave 28 relay capability in main.js');
  }
} catch (err) {
  if (!err || typeof err !== 'object' || err.code !== 'ENOENT') throw err;
}
