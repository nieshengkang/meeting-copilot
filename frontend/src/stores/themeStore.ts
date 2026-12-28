import { create } from 'zustand';

export type ThemeMode = 'light' | 'dark' | 'system';
export type ResolvedTheme = 'light' | 'dark';

export const UI_PREF_KEYS = {
  theme: 'mc.ui.theme',
  sidebarCollapsed: 'mc.ui.sidebarCollapsed',
  onboardingDismissed: 'mc.ui.onboardingDismissed',
  readinessChecklistDismissed: 'mc.ui.readinessChecklistDismissed',
  dialPosition: 'mc.ui.dialPosition',
  tourSeenVersion: 'mc.ui.tourSeenVersion',
} as const;

export function shouldAutoShowProductTour(
  appVersion: string | null | undefined,
  tourSeenVersion: string | null | undefined,
): boolean {
  const normalizedApp = typeof appVersion === 'string' ? appVersion.trim() : '';
  if (!normalizedApp) {
    return false;
  }
  const normalizedSeen = typeof tourSeenVersion === 'string' ? tourSeenVersion.trim() : '';
  return normalizedSeen !== normalizedApp;
}

function safeReadStorage(key: string): string | null {
  if (typeof window === 'undefined') {
    return null;
  }
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function safeWriteStorage(key: string, value: string): void {
  if (typeof window === 'undefined') {
    return;
  }
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Ignore storage quota or restricted context errors
  }
}

function safeRemoveStorage(key: string): void {
  if (typeof window === 'undefined') {
    return;
  }
  try {
    window.localStorage.removeItem(key);
  } catch {
    // Ignore
  }
}

export function getSystemTheme(): ResolvedTheme {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return 'light';
  }
  try {
    return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  } catch {
    return 'light';
  }
}

export function resolveTheme(mode: ThemeMode): ResolvedTheme {
  return mode === 'system' ? getSystemTheme() : mode;
}

export function applyThemeToDocument(resolved: ResolvedTheme): void {
  if (typeof document === 'undefined') {
    return;
  }
  const root = document.documentElement;
  if (resolved === 'dark') {
    root.classList.add('dark');
  } else {
    root.classList.remove('dark');
  }
  root.dataset.theme = resolved;
}

function readInitialTheme(): ThemeMode {
  const stored = safeReadStorage(UI_PREF_KEYS.theme);
  if (stored === 'light' || stored === 'dark' || stored === 'system') {
    return stored;
  }
  return 'light';
}

function readInitialBoolean(key: string): boolean {
  return safeReadStorage(key) === '1';
}

export interface ThemeStoreState {
  theme: ThemeMode;
  resolvedTheme: ResolvedTheme;
  sidebarCollapsed: boolean;
  onboardingDismissed: boolean;
  readinessChecklistDismissed: boolean;
  tourSeenVersion: string | null;

  setTheme: (theme: ThemeMode) => void;
  setSidebarCollapsed: (collapsed: boolean) => void;
  toggleSidebar: () => void;
  setOnboardingDismissed: (dismissed: boolean) => void;
  setReadinessChecklistDismissed: (dismissed: boolean) => void;
  setTourSeenVersion: (version: string | null) => void;
  syncSystemTheme: () => void;
  initThemeListener: () => () => void;
  reset: () => void;
}

const initialTheme = readInitialTheme();
const initialResolved = resolveTheme(initialTheme);
applyThemeToDocument(initialResolved);

// Only infer layout while the user has not pinned a rail preference.
export function syncSidebarLayout(live: boolean) {
  if (safeReadStorage(UI_PREF_KEYS.sidebarCollapsed) === null) {
    useThemeStore.setState({ sidebarCollapsed: live || window.innerWidth <= 1150 });
  }
}

export const useThemeStore = create<ThemeStoreState>((set, get) => ({
  theme: initialTheme,
  resolvedTheme: initialResolved,
  sidebarCollapsed: safeReadStorage(UI_PREF_KEYS.sidebarCollapsed) !== '0',
  onboardingDismissed: readInitialBoolean(UI_PREF_KEYS.onboardingDismissed),
  readinessChecklistDismissed: readInitialBoolean(UI_PREF_KEYS.readinessChecklistDismissed),
  tourSeenVersion: safeReadStorage(UI_PREF_KEYS.tourSeenVersion),

  setTheme: (theme) => {
    const resolvedTheme = resolveTheme(theme);
    safeWriteStorage(UI_PREF_KEYS.theme, theme);
    applyThemeToDocument(resolvedTheme);
    set({ theme, resolvedTheme });
  },

  setSidebarCollapsed: (collapsed) => {
    safeWriteStorage(UI_PREF_KEYS.sidebarCollapsed, collapsed ? '1' : '0');
    set({ sidebarCollapsed: collapsed });
  },

  toggleSidebar: () => {
    const next = !get().sidebarCollapsed;
    safeWriteStorage(UI_PREF_KEYS.sidebarCollapsed, next ? '1' : '0');
    set({ sidebarCollapsed: next });
  },

  setOnboardingDismissed: (dismissed) => {
    safeWriteStorage(UI_PREF_KEYS.onboardingDismissed, dismissed ? '1' : '0');
    set({ onboardingDismissed: dismissed });
  },

  setReadinessChecklistDismissed: (dismissed) => {
    safeWriteStorage(UI_PREF_KEYS.readinessChecklistDismissed, dismissed ? '1' : '0');
    set({ readinessChecklistDismissed: dismissed });
  },

  setTourSeenVersion: (version) => {
    const cleaned = typeof version === 'string' ? version.trim() : '';
    if (cleaned) {
      safeWriteStorage(UI_PREF_KEYS.tourSeenVersion, cleaned);
      set({ tourSeenVersion: cleaned });
    } else {
      safeRemoveStorage(UI_PREF_KEYS.tourSeenVersion);
      set({ tourSeenVersion: null });
    }
  },

  syncSystemTheme: () => {
    const resolvedTheme = resolveTheme(get().theme);
    applyThemeToDocument(resolvedTheme);
    set({ resolvedTheme });
  },

  initThemeListener: () => {
    const currentResolved = resolveTheme(get().theme);
    applyThemeToDocument(currentResolved);
    if (get().resolvedTheme !== currentResolved) {
      set({ resolvedTheme: currentResolved });
    }

    if (typeof window === 'undefined') {
      return () => undefined;
    }

    const cleanups: Array<() => void> = [];

    if (typeof window.matchMedia === 'function') {
      let mediaQuery: MediaQueryList | null = null;
      try {
        mediaQuery = window.matchMedia('(prefers-color-scheme: dark)');
      } catch {
        mediaQuery = null;
      }

      if (mediaQuery != null) {
        const handleChange = () => {
          if (get().theme === 'system') {
            get().syncSystemTheme();
          }
        };

        if (typeof mediaQuery.addEventListener === 'function') {
          mediaQuery.addEventListener('change', handleChange);
          const mq = mediaQuery;
          cleanups.push(() => {
            mq.removeEventListener('change', handleChange);
          });
        } else if (typeof mediaQuery.addListener === 'function') {
          mediaQuery.addListener(handleChange);
          const mq = mediaQuery;
          cleanups.push(() => {
            mq.removeListener(handleChange);
          });
        }
      }
    }

    const handleStorage = (event: StorageEvent) => {
      if (event.key !== null && event.key !== UI_PREF_KEYS.theme) {
        return;
      }
      const nextTheme = readInitialTheme();
      const nextResolved = resolveTheme(nextTheme);
      applyThemeToDocument(nextResolved);
      set({ theme: nextTheme, resolvedTheme: nextResolved });
    };

    window.addEventListener('storage', handleStorage);
    cleanups.push(() => {
      window.removeEventListener('storage', handleStorage);
    });

    return () => {
      cleanups.forEach((fn) => fn());
    };
  },

  reset: () => {
    safeRemoveStorage(UI_PREF_KEYS.theme);
    safeRemoveStorage(UI_PREF_KEYS.sidebarCollapsed);
    safeRemoveStorage(UI_PREF_KEYS.onboardingDismissed);
    safeRemoveStorage(UI_PREF_KEYS.readinessChecklistDismissed);
    safeRemoveStorage(UI_PREF_KEYS.dialPosition);
    safeRemoveStorage(UI_PREF_KEYS.tourSeenVersion);
    applyThemeToDocument('light');
    set({
      theme: 'light',
      resolvedTheme: 'light',
      sidebarCollapsed: true,
      onboardingDismissed: false,
      readinessChecklistDismissed: false,
      tourSeenVersion: null,
    });
  },
}));
