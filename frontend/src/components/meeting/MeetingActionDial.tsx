import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent as ReactKeyboardEvent,
  type PointerEvent as ReactPointerEvent,
} from 'react';
import {
  ExternalLink,
  FlaskConical,
  Mic,
  MicOff,
  Pause,
  Play,
  Plus,
  RotateCcw,
  Square,
  X,
} from 'lucide-react';
import { UI_PREF_KEYS } from '../../stores/themeStore';
import type { MeetingState } from '../../types/contract';
import { cn } from '../ui';

export const DIAL_STORAGE_KEY = UI_PREF_KEYS.dialPosition;
export const DIAL_DESKTOP_RADIUS = 88;
export const DIAL_MOBILE_RADIUS = 76;
export const DIAL_MAIN_SIZE = 52;
export const DIAL_CHILD_SIZE = 44;
export const DIAL_CHILD_RADIUS = 32;
export const DIAL_EDGE_MARGIN = 16;
export const DIAL_DRAG_THRESHOLD_PX = 6;
export const DIAL_IDLE_DIM_MS = 3000;
export const DIAL_IDLE_OPACITY = 0.78;

export type DialActionId = 'lifecycle' | 'mic' | 'floating' | 'replay' | 'stop';

export interface DialItemSpec {
  id: DialActionId;
  index: number;
  angleDeg: number;
}

/**
 * Exact 5 orbital items evenly spaced around 360° (72° clockwise step, 0° = 12 o'clock).
 * Stop stays fixed at 288° (disabled in idle) so circle symmetry & muscle memory never shift.
 */
export const RADIAL_DIAL_ITEMS: readonly DialItemSpec[] = [
  { id: 'lifecycle', index: 0, angleDeg: 0 },
  { id: 'mic', index: 1, angleDeg: 72 },
  { id: 'floating', index: 2, angleDeg: 144 },
  { id: 'replay', index: 3, angleDeg: 216 },
  { id: 'stop', index: 4, angleDeg: 288 },
] as const;

export interface DialPoint {
  x: number;
  y: number;
}

export interface DialItemPosition extends DialPoint {
  angleDeg: number;
}

export interface DialDockPosition {
  side: 'left' | 'right';
  yRatio: number;
}

export interface SafeExpandedCenterResult extends DialPoint {
  safeMargin: number;
}

function clamp(value: number, min: number, max: number): number {
  if (min > max) {
    return (min + max) / 2;
  }
  return Math.min(max, Math.max(min, value));
}

function normalizeZero(n: number): number {
  const rounded = Math.round(n * 1000) / 1000;
  return Object.is(rounded, -0) ? 0 : rounded;
}

/**
 * Computes orbital offset (x, y) from dial center for an item on a 360° ring.
 * 0° points straight up (0, -radius) and increases clockwise.
 */
export function computeDialItemPosition(
  index: number,
  total: number,
  radius: number,
): DialItemPosition {
  const safeTotal = total > 0 ? total : 1;
  const angleDeg = ((index % safeTotal) + safeTotal) % safeTotal * (360 / safeTotal);
  const radians = (angleDeg * Math.PI) / 180;
  const x = normalizeZero(Math.sin(radians) * radius);
  const y = normalizeZero(-Math.cos(radians) * radius);
  return { angleDeg: normalizeZero(angleDeg), x, y };
}

export function getDialRadius(viewportWidth: number): number {
  return viewportWidth < 768 ? DIAL_MOBILE_RADIUS : DIAL_DESKTOP_RADIUS;
}

export function computeDockedCenter(
  dock: DialDockPosition,
  viewportWidth: number,
  viewportHeight: number,
  mainSize = DIAL_MAIN_SIZE,
  edgeMargin = DIAL_EDGE_MARGIN,
): DialPoint {
  const half = mainSize / 2;
  const minX = edgeMargin + half;
  const maxX = Math.max(minX, viewportWidth - edgeMargin - half);
  const x = dock.side === 'left' ? minX : maxX;

  const minY = edgeMargin + half;
  const maxY = Math.max(minY, viewportHeight - edgeMargin - half);
  const safeRatio = Number.isFinite(dock.yRatio) ? dock.yRatio : 0.78;
  const y = clamp(safeRatio * viewportHeight, minY, maxY);

  return { x: normalizeZero(x), y: normalizeZero(y) };
}

/**
 * Computes the safe center for expanding the 360° radial ring so none of the 5 orbital
 * buttons clip outside the viewport edges.
 */
export function computeSafeExpandedCenter(
  dockCenter: DialPoint,
  viewportWidth: number,
  viewportHeight: number,
  radius: number,
  childRadius = DIAL_CHILD_RADIUS,
  extraPadding = DIAL_EDGE_MARGIN,
): SafeExpandedCenterResult {
  const safeMargin = radius + childRadius + extraPadding;
  const x =
    viewportWidth < safeMargin * 2
      ? viewportWidth / 2
      : clamp(dockCenter.x, safeMargin, viewportWidth - safeMargin);
  const y =
    viewportHeight < safeMargin * 2
      ? viewportHeight / 2
      : clamp(dockCenter.y, safeMargin, viewportHeight - safeMargin);

  return {
    x: normalizeZero(x),
    y: normalizeZero(y),
    safeMargin,
  };
}

export function snapToNearestEdge(
  centerX: number,
  centerY: number,
  viewportWidth: number,
  viewportHeight: number,
  mainSize = DIAL_MAIN_SIZE,
  edgeMargin = DIAL_EDGE_MARGIN,
): DialDockPosition {
  const side: 'left' | 'right' = centerX < viewportWidth / 2 ? 'left' : 'right';
  const half = mainSize / 2;
  const minY = edgeMargin + half;
  const maxY = Math.max(minY, viewportHeight - edgeMargin - half);
  const clampedY = clamp(centerY, minY, maxY);
  const yRatio =
    viewportHeight > 0 ? clamp(clampedY / viewportHeight, 0.05, 0.95) : 0.78;

  return { side, yRatio: Number(yRatio.toFixed(4)) };
}

export function loadDialPosition(): DialDockPosition {
  const fallback: DialDockPosition = { side: 'right', yRatio: 0.78 };
  if (typeof window === 'undefined') {
    return fallback;
  }
  try {
    const raw = window.localStorage.getItem(DIAL_STORAGE_KEY);
    if (!raw) {
      return fallback;
    }
    const parsed = JSON.parse(raw) as Partial<DialDockPosition>;
    const side = parsed.side === 'left' || parsed.side === 'right' ? parsed.side : 'right';
    const yRatio =
      typeof parsed.yRatio === 'number' && Number.isFinite(parsed.yRatio)
        ? clamp(parsed.yRatio, 0.05, 0.95)
        : 0.78;
    return { side, yRatio };
  } catch {
    return fallback;
  }
}

export function saveDialPosition(pos: DialDockPosition): void {
  if (typeof window === 'undefined') {
    return;
  }
  try {
    window.localStorage.setItem(
      DIAL_STORAGE_KEY,
      JSON.stringify({ side: pos.side, yRatio: Number(pos.yRatio.toFixed(4)) }),
    );
  } catch {
    // Ignore storage quota or restricted context errors
  }
}

function getViewportSize(): { width: number; height: number } {
  if (typeof window === 'undefined') {
    return { width: 1280, height: 800 };
  }
  return {
    width: window.innerWidth || 1280,
    height: window.innerHeight || 800,
  };
}

function readPrefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return false;
  }
  try {
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  } catch {
    return false;
  }
}

export interface MeetingActionDialProps {
  meetingState: MeetingState;
  isConnected: boolean;
  micEnabled: boolean;
  floatingOpen: boolean;
  canReplay: boolean;
  replaying: boolean;
  isFullscreenActive?: boolean;
  onStartListening: () => void;
  onPauseListening: () => void;
  onResumeListening: () => void;
  onStopListening: () => void;
  onToggleMic: () => void;
  onToggleFloatingWindow: () => void;
  onOpenReplayModal: () => void;
}

interface ResolvedDialAction {
  id: DialActionId;
  index: number;
  angleDeg: number;
  testId: string;
  label: string;
  tooltip: string;
  disabled: boolean;
  buttonClass: string;
  icon: React.ReactNode;
  onClick: () => void;
}

export function MeetingActionDial({
  meetingState,
  isConnected,
  micEnabled,
  floatingOpen,
  canReplay,
  replaying,
  isFullscreenActive = false,
  onStartListening,
  onPauseListening,
  onResumeListening,
  onStopListening,
  onToggleMic,
  onToggleFloatingWindow,
  onOpenReplayModal,
}: MeetingActionDialProps) {
  const [open, setOpen] = useState(false);
  const [dockPos, setDockPos] = useState<DialDockPosition>(() => loadDialPosition());
  const [viewport, setViewport] = useState<{ width: number; height: number }>(() =>
    getViewportSize(),
  );
  const [dragging, setDragging] = useState(false);
  const [dragCenter, setDragCenter] = useState<DialPoint | null>(null);
  const [hovered, setHovered] = useState(false);
  const [focusedWithin, setFocusedWithin] = useState(false);
  const [idleDimmed, setIdleDimmed] = useState(false);
  const [reducedMotion, setReducedMotion] = useState<boolean>(() =>
    readPrefersReducedMotion(),
  );

  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const itemRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const prevFullscreenRef = useRef(isFullscreenActive);
  const suppressNextClickRef = useRef(false);
  const dragSessionRef = useRef<{
    pointerId: number;
    startX: number;
    startY: number;
    originX: number;
    originY: number;
    latestX: number;
    latestY: number;
    moved: boolean;
  } | null>(null);

  // Track viewport resize & prefers-reduced-motion changes
  useEffect(() => {
    if (typeof window === 'undefined') {
      return;
    }
    const handleResize = () => {
      setViewport(getViewportSize());
    };
    window.addEventListener('resize', handleResize);

    let mq: MediaQueryList | null = null;
    const handleMotionChange = () => {
      setReducedMotion(readPrefersReducedMotion());
    };
    if (typeof window.matchMedia === 'function') {
      try {
        mq = window.matchMedia('(prefers-reduced-motion: reduce)');
        mq.addEventListener?.('change', handleMotionChange);
      } catch {
        mq = null;
      }
    }

    return () => {
      window.removeEventListener('resize', handleResize);
      mq?.removeEventListener?.('change', handleMotionChange);
    };
  }, []);

  const closeDial = useCallback((focusMode: 'trigger' | 'blur' = 'blur') => {
    const activeEl =
      typeof document !== 'undefined'
        ? (document.activeElement as HTMLElement | null)
        : null;
    const focusInsideMenu = Boolean(
      activeEl && menuRef.current?.contains(activeEl),
    );
    if (focusInsideMenu) {
      activeEl?.blur();
    }
    setOpen(false);
    if (focusMode === 'trigger') {
      if (
        typeof window !== 'undefined' &&
        typeof window.requestAnimationFrame === 'function'
      ) {
        window.requestAnimationFrame(() => {
          triggerRef.current?.focus();
        });
      } else {
        triggerRef.current?.focus();
      }
    }
  }, []);

  // Auto-collapse when entering fullscreen mode (Spec §5.2)
  useEffect(() => {
    if (!prevFullscreenRef.current && isFullscreenActive) {
      closeDial('blur');
    }
    prevFullscreenRef.current = isFullscreenActive;
  }, [isFullscreenActive, closeDial]);

  // Idle auto-dim after 3s while collapsed
  useEffect(() => {
    if (open || dragging || hovered || focusedWithin) {
      setIdleDimmed(false);
      return;
    }
    const timer = window.setTimeout(() => {
      setIdleDimmed(true);
    }, DIAL_IDLE_DIM_MS);
    return () => window.clearTimeout(timer);
  }, [open, dragging, hovered, focusedWithin]);

  const radius = getDialRadius(viewport.width);

  const dockedCenter = useMemo(
    () =>
      computeDockedCenter(
        dockPos,
        viewport.width,
        viewport.height,
        DIAL_MAIN_SIZE,
        DIAL_EDGE_MARGIN,
      ),
    [dockPos, viewport.width, viewport.height],
  );

  const safeExpandedCenter = useMemo(
    () =>
      computeSafeExpandedCenter(
        dockedCenter,
        viewport.width,
        viewport.height,
        radius,
        DIAL_CHILD_RADIUS,
        DIAL_EDGE_MARGIN,
      ),
    [dockedCenter, viewport.width, viewport.height, radius],
  );

  const activeCenter: DialPoint =
    dragging && dragCenter
      ? dragCenter
      : open
        ? { x: safeExpandedCenter.x, y: safeExpandedCenter.y }
        : dockedCenter;

  const actions = useMemo<ResolvedDialAction[]>(() => {
    const lifecycleAction: ResolvedDialAction =
      meetingState === 'idle'
        ? {
            id: 'lifecycle',
            index: 0,
            angleDeg: 0,
            testId: 'start-listening-btn',
            label: '开始监听',
            tooltip: isConnected ? '开始实时音频监听' : '引擎未连接，暂无法开始监听',
            disabled: !isConnected,
            buttonClass:
              'bg-brand text-white border-brand hover:bg-brand-hover shadow-popover',
            icon: <Play className="h-4 w-4" />,
            onClick: onStartListening,
          }
        : meetingState === 'listening'
          ? {
              id: 'lifecycle',
              index: 0,
              angleDeg: 0,
              testId: 'pause-listening-btn',
              label: '暂停',
              tooltip: '暂停当前会议监听',
              disabled: !isConnected,
              buttonClass:
                'bg-status-warning text-white border-status-warning hover:opacity-95 shadow-popover',
              icon: <Pause className="h-4 w-4" />,
              onClick: onPauseListening,
            }
          : {
              id: 'lifecycle',
              index: 0,
              angleDeg: 0,
              testId: 'resume-listening-btn',
              label: '恢复',
              tooltip: '恢复会议监听',
              disabled: !isConnected,
              buttonClass:
                'bg-brand text-white border-brand hover:bg-brand-hover shadow-popover',
              icon: <RotateCcw className="h-4 w-4" />,
              onClick: onResumeListening,
            };

    return [
      lifecycleAction,
      {
        id: 'mic',
        index: 1,
        angleDeg: 72,
        testId: 'toggle-mic-btn',
        label: micEnabled ? '麦克风开' : '麦克风关',
        tooltip: micEnabled ? '点击关闭麦克风采集（只听不说）' : '点击开启麦克风采集',
        disabled: false,
        buttonClass: micEnabled
          ? 'bg-surface text-status-success border-status-success/40 hover:bg-status-success/10 shadow-popover'
          : 'bg-surface text-ink-muted border-border-soft hover:bg-subtle hover:text-ink-primary shadow-popover',
        icon: micEnabled ? <Mic className="h-4 w-4" /> : <MicOff className="h-4 w-4" />,
        onClick: onToggleMic,
      },
      {
        id: 'floating',
        index: 2,
        angleDeg: 144,
        testId: 'toggle-floating-window-btn',
        label: '悬浮窗',
        tooltip: '切换置顶悬浮窗 (Ctrl+Shift+M)',
        disabled: false,
        buttonClass: floatingOpen
          ? 'bg-brand text-white border-brand hover:bg-brand-hover shadow-popover'
          : 'bg-surface text-ink-primary border-border-soft hover:border-brand/50 hover:text-brand shadow-popover',
        icon: <ExternalLink className="h-4 w-4" />,
        onClick: onToggleFloatingWindow,
      },
      {
        id: 'replay',
        index: 3,
        angleDeg: 216,
        testId: 'open-replay-modal-btn',
        label: '模拟会议',
        tooltip: '导入本地 .wav 音频或 .json 剧本模拟会议',
        disabled: !canReplay || replaying,
        buttonClass:
          'bg-surface text-amber-700 dark:text-amber-300 border-status-warning/40 hover:bg-status-warning/10 shadow-popover',
        icon: <FlaskConical className="h-4 w-4" />,
        onClick: onOpenReplayModal,
      },
      {
        id: 'stop',
        index: 4,
        angleDeg: 288,
        testId: 'stop-listening-btn',
        label: '结束会议',
        tooltip:
          meetingState === 'idle' ? '当前尚未开始会议' : '结束本次会议并生成纪要',
        disabled: !isConnected || meetingState === 'idle',
        buttonClass:
          meetingState === 'idle'
            ? 'bg-subtle text-ink-muted border-hairline shadow-soft'
            : 'bg-surface text-status-danger border-status-danger/45 hover:bg-status-danger/10 shadow-popover',
        icon: <Square className="h-3.5 w-3.5" />,
        onClick: onStopListening,
      },
    ];
  }, [
    meetingState,
    isConnected,
    micEnabled,
    floatingOpen,
    canReplay,
    replaying,
    onStartListening,
    onPauseListening,
    onResumeListening,
    onStopListening,
    onToggleMic,
    onToggleFloatingWindow,
    onOpenReplayModal,
  ]);

  // Global Escape listener while open (capture phase so it stops before fullscreen Esc!)
  useEffect(() => {
    if (!open || typeof window === 'undefined') {
      return;
    }
    const handleEsc = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        closeDial('trigger');
      }
    };
    window.addEventListener('keydown', handleEsc, true);
    return () => window.removeEventListener('keydown', handleEsc, true);
  }, [open, closeDial]);

  const focusEnabledItemAt = useCallback(
    (startIndex: number, direction: 1 | -1) => {
      const total = actions.length;
      for (let step = 0; step < total; step += 1) {
        const candidateIdx = (startIndex + step * direction + total) % total;
        const candidate = actions[candidateIdx];
        if (candidate && !candidate.disabled) {
          itemRefs.current[candidateIdx]?.focus();
          return;
        }
      }
    },
    [actions],
  );

  const handleMenuKeyDown = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    if (!open) {
      return;
    }
    const currentIdx = itemRefs.current.findIndex(
      (el) => el !== null && el === document.activeElement,
    );

    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      closeDial('trigger');
      return;
    }
    if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
      event.preventDefault();
      const start = currentIdx >= 0 ? currentIdx + 1 : 0;
      focusEnabledItemAt(start, 1);
      return;
    }
    if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
      event.preventDefault();
      const start = currentIdx >= 0 ? currentIdx - 1 : actions.length - 1;
      focusEnabledItemAt(start, -1);
      return;
    }
    if (event.key === 'Home') {
      event.preventDefault();
      focusEnabledItemAt(0, 1);
      return;
    }
    if (event.key === 'End') {
      event.preventDefault();
      focusEnabledItemAt(actions.length - 1, -1);
    }
  };

  const handleTriggerPointerDown = (event: ReactPointerEvent<HTMLButtonElement>) => {
    if (event.button !== 0 && event.pointerType === 'mouse') {
      return;
    }
    suppressNextClickRef.current = false;
    dragSessionRef.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      originX: activeCenter.x,
      originY: activeCenter.y,
      latestX: activeCenter.x,
      latestY: activeCenter.y,
      moved: false,
    };
    try {
      event.currentTarget.setPointerCapture?.(event.pointerId);
    } catch {
      // Safe fallback for jsdom or synthetic pointer events
    }
  };

  const handleTriggerPointerMove = (event: ReactPointerEvent<HTMLButtonElement>) => {
    const session = dragSessionRef.current;
    if (!session || session.pointerId !== event.pointerId) {
      return;
    }
    const dx = event.clientX - session.startX;
    const dy = event.clientY - session.startY;
    if (!Number.isFinite(dx) || !Number.isFinite(dy)) {
      return;
    }
    if (!session.moved && Math.hypot(dx, dy) >= DIAL_DRAG_THRESHOLD_PX) {
      session.moved = true;
      suppressNextClickRef.current = true;
      closeDial('blur');
      setDragging(true);
    }
    if (session.moved) {
      const half = DIAL_MAIN_SIZE / 2;
      const clampedX = clamp(
        session.originX + dx,
        DIAL_EDGE_MARGIN + half,
        Math.max(DIAL_EDGE_MARGIN + half, viewport.width - DIAL_EDGE_MARGIN - half),
      );
      const clampedY = clamp(
        session.originY + dy,
        DIAL_EDGE_MARGIN + half,
        Math.max(DIAL_EDGE_MARGIN + half, viewport.height - DIAL_EDGE_MARGIN - half),
      );
      session.latestX = clampedX;
      session.latestY = clampedY;
      setDragCenter({ x: clampedX, y: clampedY });
    }
  };

  const finishDragSession = (
    event: ReactPointerEvent<HTMLButtonElement>,
    isCancel = false,
  ) => {
    const session = dragSessionRef.current;
    if (!session || session.pointerId !== event.pointerId) {
      if (isCancel) {
        suppressNextClickRef.current = false;
      }
      return;
    }
    try {
      if (event.currentTarget.hasPointerCapture?.(event.pointerId)) {
        event.currentTarget.releasePointerCapture?.(event.pointerId);
      }
    } catch {
      // Ignore release errors
    }

    const wasMoved = session.moved;
    const finalX = session.latestX;
    const finalY = session.latestY;
    dragSessionRef.current = null;

    if (isCancel) {
      suppressNextClickRef.current = false;
    }

    if (wasMoved) {
      const snapped = snapToNearestEdge(
        finalX,
        finalY,
        viewport.width,
        viewport.height,
        DIAL_MAIN_SIZE,
        DIAL_EDGE_MARGIN,
      );
      setDockPos(snapped);
      saveDialPosition(snapped);
      setDragging(false);
      setDragCenter(null);
    }
  };

  const handleTriggerClick = () => {
    if (suppressNextClickRef.current) {
      suppressNextClickRef.current = false;
      return;
    }
    if (open) {
      closeDial('trigger');
    } else {
      setOpen(true);
    }
  };

  const handleTriggerKeyDown = (event: ReactKeyboardEvent<HTMLButtonElement>) => {
    if (event.key === 'Enter' || event.key === ' ') {
      suppressNextClickRef.current = false;
    }
    if (!open && (event.key === 'ArrowDown' || event.key === 'ArrowUp')) {
      event.preventDefault();
      suppressNextClickRef.current = false;
      setOpen(true);
      const dir: 1 | -1 = event.key === 'ArrowDown' ? 1 : -1;
      const start = dir === 1 ? 0 : actions.length - 1;
      window.requestAnimationFrame(() => focusEnabledItemAt(start, dir));
    } else if (open && event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      closeDial('trigger');
    }
  };

  const handleSelectAction = (action: ResolvedDialAction) => {
    if (action.disabled) {
      return;
    }
    const opensModal =
      action.id === 'replay' ||
      action.id === 'stop' ||
      (action.id === 'lifecycle' && meetingState === 'idle');
    // Move focus out of the menu BEFORE setting aria-hidden="true" (M-3)
    closeDial(opensModal ? 'blur' : 'trigger');
    action.onClick();
  };

  // Z-index strictly obeys Spec §5.2:
  // Normal: backdrop z-40 / dial z-[45]
  // Fullscreen (z-50): docked dial z-[55] (if expanded inside fullscreen, backdrop z-[54])
  const backdropZClass = isFullscreenActive ? 'z-[54]' : 'z-40';
  const dialZClass = isFullscreenActive ? 'z-[55]' : 'z-[45]';

  const anchorTransition =
    dragging || reducedMotion
      ? 'none'
      : 'transform 320ms cubic-bezier(0.22, 1, 0.36, 1), opacity 220ms ease';

  const anchorStyle: CSSProperties = {
    transform: `translate3d(${activeCenter.x}px, ${activeCenter.y}px, 0)`,
    transition: anchorTransition,
    opacity: idleDimmed && !open && !dragging ? DIAL_IDLE_OPACITY : 1,
    willChange: 'transform, opacity',
  };

  const mainOrbStateClasses =
    meetingState === 'listening'
      ? 'bg-brand text-white ring-4 ring-status-danger/25'
      : meetingState === 'paused'
        ? 'bg-status-warning text-white ring-4 ring-status-warning/25'
        : 'bg-brand text-white hover:bg-brand-hover ring-4 ring-brand/15';

  return (
    <>
      {/* Transparent blank-space dismiss backdrop */}
      {open ? (
        <div
          data-testid="meeting-action-dial-backdrop"
          aria-hidden="true"
          onClick={() => closeDial('blur')}
          className={cn('fixed inset-0 bg-transparent', backdropZClass)}
        />
      ) : null}

      {/* GPU-positioned Radial Dial Anchor */}
      <div
        data-testid="meeting-action-dial"
        data-state={open ? 'open' : 'closed'}
        data-dock-side={dockPos.side}
        data-idle-dimmed={idleDimmed && !open ? 'true' : 'false'}
        data-fullscreen-docked={isFullscreenActive ? 'true' : 'false'}
        style={anchorStyle}
        onMouseEnter={() => setHovered(true)}
        onMouseLeave={() => setHovered(false)}
        onFocusCapture={() => setFocusedWithin(true)}
        onBlurCapture={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
            setFocusedWithin(false);
          }
        }}
        onKeyDown={handleMenuKeyDown}
        className={cn(
          'fixed left-0 top-0 select-none',
          dialZClass,
          'motion-reduce:transition-none',
        )}
      >
        {/* Subtle orbital guide ring when expanded */}
        <div
          aria-hidden="true"
          style={{
            width: radius * 2,
            height: radius * 2,
            transform: open
              ? 'translate3d(-50%, -50%, 0) scale(1)'
              : 'translate3d(-50%, -50%, 0) scale(0.35)',
            opacity: open ? 1 : 0,
            transition: reducedMotion
              ? 'none'
              : open
                ? 'transform 340ms cubic-bezier(0.34, 1.4, 0.64, 1), opacity 220ms ease'
                : 'transform 260ms cubic-bezier(0.4, 0, 0.2, 1), opacity 200ms ease',
          }}
          className="pointer-events-none absolute left-0 top-0 rounded-full border border-dashed border-brand/25 bg-surface/30 backdrop-blur-[2px]"
        />

        {/* 360° Orbital Menu Items */}
        <div
          ref={menuRef}
          role="menu"
          aria-label="会议快捷操作菜单"
          aria-hidden={!open}
          data-testid="meeting-action-dial-menu"
          data-state={open ? 'open' : 'closed'}
          className={cn(
            'absolute left-0 top-0',
            open ? 'pointer-events-auto' : 'pointer-events-none',
          )}
        >
          {actions.map((action, idx) => {
            const pos = computeDialItemPosition(idx, actions.length, radius);
            const itemStyle: CSSProperties = {
              transform: open
                ? `translate3d(${pos.x}px, ${pos.y}px, 0) translate3d(-50%, -50%, 0) scale(1)`
                : 'translate3d(0px, 0px, 0) translate3d(-50%, -50%, 0) scale(0.35)',
              opacity: open ? 1 : 0,
              transition: reducedMotion
                ? 'none'
                : open
                  ? `transform 380ms cubic-bezier(0.34, 1.4, 0.64, 1) ${idx * 24}ms, opacity 240ms ease ${idx * 24}ms`
                  : 'transform 300ms cubic-bezier(0.4, 0, 0.2, 1), opacity 200ms ease',
              willChange: 'transform, opacity',
            };

            return (
              <div
                key={action.id}
                style={itemStyle}
                data-testid={`dial-orbit-slot-${action.id}`}
                data-angle={pos.angleDeg}
                className="absolute left-0 top-0 flex h-11 w-11 items-center justify-center"
              >
                <button
                  ref={(el) => {
                    itemRefs.current[idx] = el;
                  }}
                  type="button"
                  role="menuitem"
                  tabIndex={open ? 0 : -1}
                  disabled={action.disabled}
                  data-testid={action.testId}
                  data-angle={pos.angleDeg}
                  aria-label={action.label}
                  title={action.tooltip}
                  onClick={() => handleSelectAction(action)}
                  className={cn(
                    'flex h-11 w-11 items-center justify-center rounded-full border transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 disabled:cursor-not-allowed disabled:opacity-55',
                    action.buttonClass,
                  )}
                >
                  {action.icon}
                </button>
                <span
                  aria-hidden="true"
                  className={cn(
                    'pointer-events-none absolute left-1/2 top-full mt-1 -translate-x-1/2 whitespace-nowrap rounded-full border border-hairline bg-surface/95 px-2 py-0.5 text-[10px] font-medium text-ink-primary shadow-soft',
                    action.disabled && 'text-ink-muted opacity-75',
                  )}
                >
                  {action.label}
                </span>
              </div>
            );
          })}
        </div>

        {/* Center Main Floating Trigger Orb */}
        <button
          ref={triggerRef}
          type="button"
          data-testid="meeting-action-dial-trigger"
          aria-expanded={open}
          aria-haspopup="menu"
          aria-label="会议快捷操作圆盘"
          title={
            open
              ? '收起会议快捷操作圆盘 (Esc)'
              : '点击展开会议控制圆盘，按住可拖拽吸附左右边缘'
          }
          onPointerDown={handleTriggerPointerDown}
          onPointerMove={handleTriggerPointerMove}
          onPointerUp={(e) => finishDragSession(e, false)}
          onPointerCancel={(e) => finishDragSession(e, true)}
          onClick={handleTriggerClick}
          onKeyDown={handleTriggerKeyDown}
          style={{
            width: DIAL_MAIN_SIZE,
            height: DIAL_MAIN_SIZE,
            transform: 'translate3d(-50%, -50%, 0)',
            touchAction: 'none',
          }}
          className={cn(
            'relative flex cursor-grab items-center justify-center rounded-full shadow-modal transition-colors duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 active:cursor-grabbing',
            mainOrbStateClasses,
          )}
        >
          {/* Live recording pulse indicator dot on collapsed orb */}
          {!open && meetingState === 'listening' ? (
            <span
              aria-hidden="true"
              className="absolute right-0.5 top-0.5 flex h-3 w-3"
            >
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-status-danger opacity-75" />
              <span className="relative inline-flex h-3 w-3 rounded-full border-2 border-white bg-status-danger" />
            </span>
          ) : null}

          <span
            className={cn(
              'inline-flex items-center justify-center transition-transform duration-200 motion-reduce:transition-none',
              open && 'rotate-90',
            )}
          >
            {open ? <X className="h-5 w-5" /> : <Plus className="h-5 w-5" />}
          </span>
        </button>
      </div>
    </>
  );
}
