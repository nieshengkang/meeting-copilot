import * as fs from 'node:fs';
import * as path from 'node:path';
import type { GlobalShortcutId, ResolvedWindowTheme } from './types';

export interface WindowBoundsRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface DesktopPrefsDocument {
  mainBounds?: WindowBoundsRect;
  floatingBounds?: WindowBoundsRect;
  floatingContentProtection?: boolean;
  floatingOpacity?: number;
  shortcuts?: Partial<Record<GlobalShortcutId, string>>;
  windowTheme?: ResolvedWindowTheme;
}

export const DEFAULT_GLOBAL_SHORTCUTS: Record<GlobalShortcutId, string> = {
  toggle_floating: 'Alt+Shift+M',
  toggle_recording: 'Alt+Shift+R',
  explain_now: 'Alt+Shift+E',
  focus_ask: 'Alt+Shift+Q',
  bookmark_latest: 'Alt+Shift+B',
  boss_hide: 'Alt+Shift+H',
};

export const GLOBAL_SHORTCUT_LABELS: Record<GlobalShortcutId, string> = {
  toggle_floating: '显示 / 隐藏悬浮窗',
  toggle_recording: '开始 / 暂停 / 继续记录',
  explain_now: '立即解释当前新增发言',
  focus_ask: '呼出悬浮窗并聚焦追问',
  bookmark_latest: '盲操标记最新卡片「没听懂 / 重点」',
  boss_hide: '老板键（瞬间隐藏全部窗口）',
};

export const GLOBAL_SHORTCUT_ORDER: readonly GlobalShortcutId[] = [
  'toggle_floating',
  'toggle_recording',
  'explain_now',
  'focus_ask',
  'bookmark_latest',
  'boss_hide',
] as const;

export interface DisplayWorkArea {
  x: number;
  y: number;
  width: number;
  height: number;
}

/**
 * Ensures saved window bounds still have a visible intersection on at least one
 * connected monitor (protects against unplugged secondary displays).
 */
export function sanitizeWindowBounds(
  saved: WindowBoundsRect | undefined,
  workAreas: readonly DisplayWorkArea[],
  fallback: { width: number; height: number; minWidth: number; minHeight: number },
): { x?: number; y?: number; width: number; height: number } {
  if (
    !saved ||
    !Number.isFinite(saved.x) ||
    !Number.isFinite(saved.y) ||
    !Number.isFinite(saved.width) ||
    !Number.isFinite(saved.height)
  ) {
    return { width: fallback.width, height: fallback.height };
  }

  const width = Math.max(fallback.minWidth, Math.round(saved.width));
  const height = Math.max(fallback.minHeight, Math.round(saved.height));
  const x = Math.round(saved.x);
  const y = Math.round(saved.y);

  if (workAreas.length === 0) {
    return { x, y, width, height };
  }

  const isVisibleOnAnyDisplay = workAreas.some((area) => {
    const overlapX = Math.min(x + width, area.x + area.width) - Math.max(x, area.x);
    const overlapY = Math.min(y + height, area.y + area.height) - Math.max(y, area.y);
    return overlapX >= 80 && overlapY >= 40;
  });

  if (!isVisibleOnAnyDisplay) {
    return { width: fallback.width, height: fallback.height };
  }

  return { x, y, width, height };
}

export function resolveShortcutsMap(
  overrides?: Partial<Record<GlobalShortcutId, string>>,
): Record<GlobalShortcutId, string> {
  const result: Record<GlobalShortcutId, string> = { ...DEFAULT_GLOBAL_SHORTCUTS };
  if (!overrides) {
    return result;
  }
  for (const id of GLOBAL_SHORTCUT_ORDER) {
    const raw = overrides[id];
    if (typeof raw === 'string' && raw.trim().length > 0) {
      result[id] = raw.trim();
    }
  }
  return result;
}

export function loadDesktopPrefs(filePath: string): DesktopPrefsDocument {
  try {
    if (!fs.existsSync(filePath)) {
      return {};
    }
    const raw = fs.readFileSync(filePath, 'utf-8');
    const parsed: unknown = JSON.parse(raw);
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
      return parsed as DesktopPrefsDocument;
    }
    return {};
  } catch {
    return {};
  }
}

export function saveDesktopPrefs(filePath: string, prefs: DesktopPrefsDocument): void {
  try {
    fs.mkdirSync(path.dirname(filePath), { recursive: true });
    fs.writeFileSync(filePath, JSON.stringify(prefs, null, 2), 'utf-8');
  } catch {
    // Best-effort persistence
  }
}
