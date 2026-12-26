import { memo } from 'react';

/** Scalable linework shared by the welcome, sound check and explanation card. */
export const VoiceWave = memo(function VoiceWave({ className }: { className: string }) {
  return (
    <svg viewBox="0 0 900 460" fill="none" aria-hidden="true" preserveAspectRatio="none"
      className={`pointer-events-none absolute overflow-visible [mask-image:linear-gradient(to_right,transparent,#000_26%)] ${className}`}>
      {Array.from({ length: 100 }, (_, j) => {
        const t = j / 100;
        const a = t * 1.15;
        const d = `M-1 ${250+60*t} C180 ${296-90*t} 270 ${74+396*t} 407 ${205+127*t} S580 ${30-90*a} 722 ${92+210*a} S856 ${280-118*t} 958 ${169-t*66}`;
        return <path key={j} d={d} stroke={`hsl(${218 + t * 20} 93% ${48 + 14 * Math.sin(t * Math.PI)}%)`}
          opacity={0.38 + t * 0.45} strokeWidth={1.25 + 0.45 * t} />;
      })}
    </svg>
  );
});
