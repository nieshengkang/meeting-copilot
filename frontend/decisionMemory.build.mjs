// Offline candidate only. A fresh output root keeps ordinary builds untouched.
import { mkdir, copyFile, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { build as bundle } from 'esbuild';
import { build } from 'vite';

const root = fileURLToPath(new URL('.', import.meta.url));
const output = path.resolve(process.argv[2]);
await mkdir(output);
const outdir = path.join(output, 'dist-electron');
await bundle({
  absWorkingDir: root,
  entryPoints: ['main', 'preload', 'splashPreload', 'decisionMemoryDialogPreload'].map(file => 'electron/' + file + '.ts'),
  outdir, platform: 'node', format: 'cjs', bundle: true, target: 'node20',
  define: { J4_BUILD_ENABLED: 'true' }, inject: ['./electron/decisionMemoryBridge.ts'], external: ['electron'],
});
await copyFile(path.join(root, 'electron/decisionMemoryDialog.html'), path.join(outdir, 'decisionMemoryDialog.html'));
await writeFile(path.join(output, 'package.json'), JSON.stringify({
  name: 'meeting-copilot-j4', version: '1.15.2', main: 'dist-electron/main.js', private: true,
}));
process.chdir(root);
await build({ root, mode: 'j4', build: { outDir: path.join(output, 'dist'), sourcemap: false } });
