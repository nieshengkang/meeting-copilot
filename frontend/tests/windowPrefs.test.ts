import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  DEFAULT_GLOBAL_SHORTCUTS,
  loadDesktopPrefs,
  resolveShortcutsMap,
  sanitizeWindowBounds,
  saveDesktopPrefs,
} from '../electron/windowPrefs';

describe('Wave 8 P0 (M8-FE-003/004/005): Window bounds persistence & shortcut resolution', () => {
  it('restores bounds on active display and resets off-screen bounds after monitor unplug', () => {
    const primary = [{ x: 0, y: 0, width: 1920, height: 1040 }];
    const fallback = { width: 400, height: 540, minWidth: 340, minHeight: 320 };

    // Valid position on primary monitor preserved
    const valid = sanitizeWindowBounds(
      { x: 1450, y: 120, width: 420, height: 580 },
      primary,
      fallback,
    );
    expect(valid).toEqual({ x: 1450, y: 120, width: 420, height: 580 });

    // Saved on unplugged secondary monitor (x=2500) -> safely falls back to default size centered
    const offScreen = sanitizeWindowBounds(
      { x: 2500, y: 100, width: 420, height: 580 },
      primary,
      fallback,
    );
    expect(offScreen).toEqual({ width: 400, height: 540 });
  });

  it('resolves custom shortcuts over Alt+Shift defaults and round-trips desktop-prefs.json', () => {
    const resolved = resolveShortcutsMap({ toggle_floating: 'Alt+Shift+F' });
    expect(resolved.toggle_floating).toBe('Alt+Shift+F');
    expect(resolved.toggle_recording).toBe(DEFAULT_GLOBAL_SHORTCUTS.toggle_recording);

    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'mc-prefs-'));
    const prefsFile = path.join(tmpDir, 'desktop-prefs.json');
    saveDesktopPrefs(prefsFile, {
      floatingContentProtection: true,
      floatingOpacity: 0.85,
      shortcuts: { toggle_floating: 'Alt+Shift+F' },
    });
    const loaded = loadDesktopPrefs(prefsFile);
    expect(loaded.floatingContentProtection).toBe(true);
    expect(loaded.floatingOpacity).toBe(0.85);
    expect(loaded.shortcuts?.toggle_floating).toBe('Alt+Shift+F');
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });
});
