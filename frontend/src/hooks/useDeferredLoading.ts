import { useEffect, useRef, useState } from 'react';

export interface DeferredLoadingOptions {
  /** Wait this many ms before revealing a skeleton for local queries (Screen P Tier 1: 200-300ms). */
  delayMs?: number;
  /** Optional minimum visible duration once shown to avoid 1-frame pop-in/out. */
  minDisplayMs?: number;
  /** Bypass delay (e.g. cold empty first paint with zero data currently on screen). */
  immediate?: boolean;
}

/**
 * Wave 15 (Figma Screen P · Tier 1 < 300ms Silent Anti-Flicker):
 * Delays skeleton reveal by `delayMs` (default 240ms) during warm local queries / tab or
 * range switches so fast SQLite / loopback responses (< 240ms) never flash a skeleton.
 */
export function useDeferredLoading(
  loading: boolean,
  options: DeferredLoadingOptions = {},
): boolean {
  const { delayMs = 240, minDisplayMs = 0, immediate = false } = options;
  const [visible, setVisible] = useState<boolean>(() => Boolean(loading && immediate));
  const shownAtRef = useRef<number | null>(loading && immediate ? Date.now() : null);

  useEffect(() => {
    if (loading) {
      if (immediate) {
        if (!visible) {
          shownAtRef.current = Date.now();
          setVisible(true);
        }
        return undefined;
      }
      if (visible) {
        return undefined;
      }
      const timer = window.setTimeout(() => {
        shownAtRef.current = Date.now();
        setVisible(true);
      }, delayMs);
      return () => window.clearTimeout(timer);
    }

    if (!visible) {
      shownAtRef.current = null;
      return undefined;
    }

    const elapsed = shownAtRef.current ? Date.now() - shownAtRef.current : minDisplayMs;
    const remaining = Math.max(0, minDisplayMs - elapsed);
    if (remaining === 0) {
      shownAtRef.current = null;
      setVisible(false);
      return undefined;
    }
    const hideTimer = window.setTimeout(() => {
      shownAtRef.current = null;
      setVisible(false);
    }, remaining);
    return () => window.clearTimeout(hideTimer);
  }, [loading, delayMs, minDisplayMs, immediate, visible]);

  if (!loading && minDisplayMs === 0) {
    return false;
  }
  return loading && immediate ? true : visible;
}
