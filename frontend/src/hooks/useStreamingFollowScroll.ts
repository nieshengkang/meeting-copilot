import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type MutableRefObject,
} from 'react';

export interface UseStreamingFollowScrollOptions {
  containerRef: MutableRefObject<HTMLDivElement | null>;
  activeItemId: string | null;
  activeSection: string | null;
  isStreaming: boolean;
  contentRevision: number | string;
  getItemElement: (itemId: string) => HTMLElement | null;
  getSectionElement?: (itemId: string, section: string) => HTMLElement | null;
  pauseThresholdPx?: number;
  resumeThresholdPx?: number;
  topOffsetPx?: number;
  enabled?: boolean;
}

export interface UseStreamingFollowScrollResult {
  isFollowing: boolean;
  hasUnseenContent: boolean;
  showResumeButton: boolean;
  onContainerScroll: () => void;
  resumeFollow: () => void;
}

export function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return false;
  }
  try {
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  } catch {
    return false;
  }
}

function getRelativeTop(container: HTMLElement, target: HTMLElement): number {
  const containerRect = container.getBoundingClientRect();
  const targetRect = target.getBoundingClientRect();
  // When jsdom returns zero rects, fall back to offsetTop
  if (
    containerRect.height === 0 &&
    targetRect.height === 0 &&
    targetRect.top === 0 &&
    containerRect.top === 0
  ) {
    return target.offsetTop;
  }
  return targetRect.top - containerRect.top + container.scrollTop;
}

function getElementHeight(target: HTMLElement): number {
  const rectHeight = target.getBoundingClientRect().height;
  return rectHeight > 0 ? rectHeight : target.offsetHeight;
}

function applyContainerScroll(
  container: HTMLElement,
  top: number,
  smooth: boolean,
): void {
  const maxScroll = Math.max(0, container.scrollHeight - container.clientHeight);
  const clamped = Math.max(0, Math.min(top, maxScroll > 0 ? maxScroll : top));
  const behavior: ScrollBehavior =
    smooth && !prefersReducedMotion() ? 'smooth' : 'auto';
  if (typeof container.scrollTo === 'function') {
    container.scrollTo({ top: clamped, behavior });
  }
  // Ensure scrollTop reflects target synchronously in jsdom / non-smooth paths
  if (behavior === 'auto') {
    container.scrollTop = clamped;
  }
}

/**
 * Reusable section-aware streaming follow-scroll hook (M7-FE-002).
 *
 * Rules:
 * - New active item -> align item header near container top (smooth unless reduced motion).
 * - Section transition (e.g. talk -> logic -> relation -> questions) -> align new section header near top.
 * - Same-section token delta -> keep current section bottom visible (instant, rAF-throttled).
 * - User scrolls up past pauseThresholdPx -> pause auto-follow & show "回到最新".
 * - User clicks "回到最新" or scrolls back within resumeThresholdPx -> resume auto-follow.
 * - Stream done (isStreaming === false) -> stop auto-scrolling and hold current reading position.
 */
export function useStreamingFollowScroll({
  containerRef,
  activeItemId,
  activeSection,
  isStreaming,
  contentRevision,
  getItemElement,
  getSectionElement,
  pauseThresholdPx = 96,
  resumeThresholdPx = 40,
  topOffsetPx = 12,
  enabled = true,
}: UseStreamingFollowScrollOptions): UseStreamingFollowScrollResult {
  const [isFollowing, setIsFollowing] = useState(true);
  const [hasUnseenContent, setHasUnseenContent] = useState(false);

  const isFollowingRef = useRef(isFollowing);
  isFollowingRef.current = isFollowing;

  const prevItemIdRef = useRef<string | null>(null);
  const prevSectionRef = useRef<string | null>(null);
  const prevRevisionRef = useRef<number | string>(contentRevision);
  const lastScrollTopRef = useRef<number>(0);
  const programmaticUntilRef = useRef<number>(0);
  const rafIdRef = useRef<number | null>(null);

  const computeTargetBottom = useCallback(
    (container: HTMLElement): number => {
      if (activeItemId && activeSection && getSectionElement) {
        const secEl = getSectionElement(activeItemId, activeSection);
        if (secEl) {
          const bottom = getRelativeTop(container, secEl) + getElementHeight(secEl);
          if (bottom > 0 || container.scrollHeight === 0) {
            return bottom;
          }
        }
      }
      if (activeItemId) {
        const itemEl = getItemElement(activeItemId);
        if (itemEl) {
          const bottom = getRelativeTop(container, itemEl) + getElementHeight(itemEl);
          if (bottom > 0 || container.scrollHeight === 0) {
            return bottom;
          }
        }
      }
      return container.scrollHeight;
    },
    [activeItemId, activeSection, getItemElement, getSectionElement],
  );

  const performScroll = useCallback(
    (top: number, smooth: boolean) => {
      const container = containerRef.current;
      if (!container) {
        return;
      }
      programmaticUntilRef.current = Date.now() + (smooth ? 380 : 80);
      applyContainerScroll(container, top, smooth);
      lastScrollTopRef.current = container.scrollTop;
    },
    [containerRef],
  );

  const scheduleFollow = useCallback(
    (mode: 'item-header' | 'section-header' | 'section-bottom') => {
      if (rafIdRef.current !== null && typeof window !== 'undefined' && window.cancelAnimationFrame) {
        window.cancelAnimationFrame(rafIdRef.current);
      }

      const execute = () => {
        rafIdRef.current = null;
        const container = containerRef.current;
        if (!container || !activeItemId || !isFollowingRef.current) {
          return;
        }

        if (mode === 'item-header') {
          const itemEl = getItemElement(activeItemId);
          if (itemEl) {
            const top = Math.max(0, getRelativeTop(container, itemEl) - topOffsetPx);
            performScroll(top, true);
          }
          return;
        }

        if (mode === 'section-header' && activeSection && getSectionElement) {
          const secEl = getSectionElement(activeItemId, activeSection);
          if (secEl) {
            const top = Math.max(0, getRelativeTop(container, secEl) - topOffsetPx);
            performScroll(top, true);
            return;
          }
        }

        // 'section-bottom': keep current section's bottom inside viewport without jumping to card end
        const targetBottom = computeTargetBottom(container);
        const viewportBottom = container.scrollTop + container.clientHeight;
        if (targetBottom > viewportBottom - 16) {
          const desiredTop = Math.max(0, targetBottom - container.clientHeight + 24);
          performScroll(desiredTop, false);
        }
      };

      if (typeof window !== 'undefined' && typeof window.requestAnimationFrame === 'function') {
        rafIdRef.current = window.requestAnimationFrame(execute);
      } else {
        execute();
      }
    },
    [
      activeItemId,
      activeSection,
      computeTargetBottom,
      containerRef,
      getItemElement,
      getSectionElement,
      performScroll,
      topOffsetPx,
    ],
  );

  useEffect(() => {
    return () => {
      if (rafIdRef.current !== null && typeof window !== 'undefined' && window.cancelAnimationFrame) {
        window.cancelAnimationFrame(rafIdRef.current);
      }
    };
  }, []);

  useEffect(() => {
    if (!enabled || !isStreaming || !activeItemId) {
      prevRevisionRef.current = contentRevision;
      return;
    }

    const itemChanged = prevItemIdRef.current !== activeItemId;
    const sectionChanged = !itemChanged && prevSectionRef.current !== activeSection;
    const revisionChanged = prevRevisionRef.current !== contentRevision;

    prevItemIdRef.current = activeItemId;
    prevSectionRef.current = activeSection;
    prevRevisionRef.current = contentRevision;

    if (!isFollowingRef.current) {
      if (itemChanged || sectionChanged || revisionChanged) {
        setHasUnseenContent(true);
      }
      return;
    }

    if (itemChanged) {
      scheduleFollow('item-header');
    } else if (sectionChanged && activeSection) {
      scheduleFollow('section-header');
    } else if (revisionChanged) {
      scheduleFollow('section-bottom');
    }
  }, [enabled, isStreaming, activeItemId, activeSection, contentRevision, scheduleFollow]);

  const onContainerScroll = useCallback(() => {
    const container = containerRef.current;
    if (!container || !enabled) {
      return;
    }
    const currentTop = container.scrollTop;
    const prevTop = lastScrollTopRef.current;
    lastScrollTopRef.current = currentTop;

    if (Date.now() < programmaticUntilRef.current) {
      return;
    }

    const targetBottom = computeTargetBottom(container);
    const viewportBottom = currentTop + container.clientHeight;
    const distanceFromTarget = targetBottom - viewportBottom;

    if (isFollowingRef.current) {
      const scrolledUp = currentTop < prevTop - 2;
      if (scrolledUp && distanceFromTarget > pauseThresholdPx) {
        isFollowingRef.current = false;
        setIsFollowing(false);
      }
    } else if (distanceFromTarget <= resumeThresholdPx) {
      isFollowingRef.current = true;
      setIsFollowing(true);
      setHasUnseenContent(false);
    }
  }, [
    computeTargetBottom,
    containerRef,
    enabled,
    pauseThresholdPx,
    resumeThresholdPx,
  ]);

  const resumeFollow = useCallback(() => {
    isFollowingRef.current = true;
    setIsFollowing(true);
    setHasUnseenContent(false);
    const container = containerRef.current;
    if (!container) {
      return;
    }
    const targetBottom = computeTargetBottom(container);
    const desiredTop = Math.max(0, targetBottom - container.clientHeight + 24);
    performScroll(desiredTop, true);
  }, [computeTargetBottom, containerRef, performScroll]);

  return {
    isFollowing,
    hasUnseenContent,
    showResumeButton: !isFollowing && (hasUnseenContent || isStreaming),
    onContainerScroll,
    resumeFollow,
  };
}
