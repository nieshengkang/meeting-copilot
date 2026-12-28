// The normal preload stays unprivileged. Electron sandbox preloads cannot
// import local runtime modules, so inject the bridge only in the opt-in file.
import { copyFile, readFile } from 'node:fs/promises';
import { build } from 'esbuild';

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
for (const name of ['preload', 'decisionMemoryPreload', 'decisionMemoryDialogPreload']) {
  const js = await readFile('dist-electron/' + name + '.js', 'utf8');
  if (/require\((?!['"]electron['"])|X-MC-J4-Capability|J4\/1 /.test(js)
    || (name === 'preload' && js.includes('decisionMemory'))) {
    throw Error('Unexpected sandbox dependency or capability in ' + name);
  }
}
