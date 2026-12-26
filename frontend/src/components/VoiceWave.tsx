import { memo, useEffect, useRef } from 'react';
import './workspaceMotion.css';

interface VoiceWaveProps {
  className: string;
  interactive?: boolean;
}

const lines = Array.from({ length: 100 }, (_, j) => {
  const t = j / 100;
  const a = t * 1.15;
  const d = `M-1 ${250 + 60*t} C180 ${296 - 90*t} 270 ${74 + 396*t} 407 ${205 + 127*t} S580 ${30 - 90*a} 722 ${92 + 210*a} S856 ${280 - 118*t} 958 ${169 - t*66}`;
  return <path key={j} d={d} stroke={`hsl(${218 + t * 20} 93% ${48 + 14 * Math.sin(t * Math.PI)}%)`}
    opacity={0.38 + t * 0.45} strokeWidth={1.25 + 0.45 * t} />;
});

/** Keep the reading surface still. Only the welcome and preparation artwork tracks a pointer. */
export const VoiceWave = memo(function VoiceWave({ className, interactive = false }: VoiceWaveProps) {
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

  const ribbon = (
    <svg viewBox="0 0 900 460" fill="none" preserveAspectRatio="none" className="mc-wave-face">
      {lines}
    </svg>
  );
  return (
    <div ref={stageRef} aria-hidden="true" className={`mc-wave-stage pointer-events-none absolute ${className}`}>
      {interactive ? (
        <div className="mc-wave-rig">
          {ribbon}
          <svg viewBox="0 0 900 460" fill="none" preserveAspectRatio="none" className="mc-wave-glint">
            {lines.filter((_, i) => i % 12 === 0)}
          </svg>
        </div>
      ) : ribbon}
    </div>
  );
});
