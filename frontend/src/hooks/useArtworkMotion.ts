import { useEffect, useRef } from 'react';

/** Keep content stationary and respect OS motion preferences. */
export function useArtworkMotion(interactive = true) {
  const stageRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const stage = stageRef.current;
    const host = stage?.parentElement;
    if (!interactive || !stage || !host || !window.matchMedia) return;
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    let frame: number | null = null;
    let x = 0;
    let y = 0;
    const reset = () => {
      if (frame !== null) cancelAnimationFrame(frame);
      frame = null;
      stage.style.removeProperty('--turn');
      stage.style.removeProperty('--pitch');
    };
    const track = (event: PointerEvent) => {
      if (motion.matches || event.pointerType === 'touch') return;
      x = event.clientX;
      y = event.clientY;
      if (frame !== null) return;
      frame = requestAnimationFrame(() => {
        frame = null;
        const box = host.getBoundingClientRect();
        if (!box.width || !box.height) return;
        const range = (stage.offsetWidth > box.width ? 8 : 16);
        stage.style.setProperty('--turn', `${((x - box.left) / box.width - 0.5) * range}deg`);
        stage.style.setProperty('--pitch', `${(0.5 - (y - box.top) / box.height) * range * 1.6}deg`);
      });
    };
    host.addEventListener('pointermove', track);
    host.addEventListener('pointerleave', reset);
    host.addEventListener('pointercancel', reset);
    motion.addEventListener?.('change', reset);
    return () => {
      reset();
      host.removeEventListener('pointermove', track);
      host.removeEventListener('pointerleave', reset);
      host.removeEventListener('pointercancel', reset);
      motion.removeEventListener?.('change', reset);
    };
  }, [interactive]);
  return stageRef;
}
