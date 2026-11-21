import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { IPC_CHANNELS } from '../electron/types';

describe('Electron sandboxed preload guard', () => {
  it('contains zero runtime imports from relative modules (sandbox: true compatibility)', () => {
    const preloadPath = path.resolve(__dirname, '..', 'electron', 'preload.ts');
    const source = fs.readFileSync(preloadPath, 'utf-8');
    const codeOnly = source
      .replace(/\/\*[\s\S]*?\*\//g, '')
      .replace(/^\s*\/\/.*$/gm, '');

    // Every relative import in preload.ts MUST be `import type ...` so tsc emits zero `require('./...')`
    const relativeImportMatches = codeOnly.matchAll(/^\s*import\s+(?!type\b)[^;]*?from\s+['"]\.\.?\/[^'"]+['"]/gm);
    expect([...relativeImportMatches]).toEqual([]);

    // No direct relative require(...) calls either
    const relativeRequireMatches = codeOnly.matchAll(/require\(\s*['"]\.\.?\/[^'"]+['"]\s*\)/g);
    expect([...relativeRequireMatches]).toEqual([]);

    // Verify every IPC_CHANNELS value from types.ts is present in preload.ts
    for (const channel of Object.values(IPC_CHANNELS)) {
      expect(source).toContain(`'${channel}'`);
    }
  });
});
