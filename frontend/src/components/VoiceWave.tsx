import { memo } from 'react';
import { useArtworkMotion } from '../hooks/useArtworkMotion';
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
  const stageRef = useArtworkMotion(interactive);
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
