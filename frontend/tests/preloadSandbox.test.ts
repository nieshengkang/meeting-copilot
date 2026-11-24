import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { IPC_CHANNELS, SPLASH_STATE_CHANNEL } from '../electron/types';

function assertZeroRelativeRuntimeImports(filePath: string): string {
  const source = fs.readFileSync(filePath, 'utf-8');
  const codeOnly = source
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/^\s*\/\/.*$/gm, '');

  // Every relative import in sandboxed preloads MUST be `import type ...` so tsc emits zero `require('./...')`
  const relativeImportMatches = codeOnly.matchAll(
    /^\s*import\s+(?!type\b)[^;]*?from\s+['"]\.\.?\/[^'"]+['"]/gm,
  );
  expect([...relativeImportMatches]).toEqual([]);

  // No direct relative require(...) calls either
  const relativeRequireMatches = codeOnly.matchAll(/require\(\s*['"]\.\.?\/[^'"]+['"]\s*\)/g);
  expect([...relativeRequireMatches]).toEqual([]);

  return source;
}

describe('Electron sandboxed preload guard', () => {
  it('preload.ts contains zero runtime imports from relative modules and covers all IPC_CHANNELS', () => {
    const preloadPath = path.resolve(__dirname, '..', 'electron', 'preload.ts');
    const source = assertZeroRelativeRuntimeImports(preloadPath);

    for (const channel of Object.values(IPC_CHANNELS)) {
      expect(source).toContain(`'${channel}'`);
    }
  });

  it('splashPreload.ts contains zero runtime imports from relative modules and listens to SPLASH_STATE_CHANNEL', () => {
    const splashPreloadPath = path.resolve(__dirname, '..', 'electron', 'splashPreload.ts');
    const source = assertZeroRelativeRuntimeImports(splashPreloadPath);

    expect(source).toContain(`'${SPLASH_STATE_CHANNEL}'`);
  });
});
