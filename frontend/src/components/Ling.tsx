import { memo, useId } from 'react';
import { AudioLines, MessageSquareText, Sparkle } from 'lucide-react';
import listen from '../assets/ling/listen.png';
import inspect from '../assets/ling/inspect.png';
import study from '../assets/ling/study.png';
import note from '../assets/ling/note.png';
import finish from '../assets/ling/finish.png';
import { useArtworkMotion } from '../hooks/useArtworkMotion';
import './Ling.css';

const hello = import.meta.env.BASE_URL + 'hello-ling.png';
const poses = { hello, listen, inspect, study, note, finish };
type LingProps = { pose: keyof typeof poses; size?: number; className?: string };

/** Decorative only. State and evidence must always be readable without the mascot. */
export function Ling({ pose, size = 56, className = '' }: LingProps) {
  return (
    <img src={poses[pose]} width={size} height={size} alt="" aria-hidden="true"
      draggable={false} className={`pointer-events-none select-none object-contain ${className}`} />
  );
}

export const LingPortrait = memo(function LingPortrait({ pose }: Pick<LingProps, 'pose'>) {
  const gradient = useId();
  const stageRef = useArtworkMotion();
  return (
    <div ref={stageRef} className="ling-portrait" aria-hidden="true">
      <svg className="ling-wave" viewBox="0 0 1200 340" preserveAspectRatio="none">
        <defs>
          <linearGradient id={gradient} gradientUnits="userSpaceOnUse" x1="0" x2="1200">
            <stop stopColor="#96c8ff" stopOpacity="0" />
            <stop offset=".43" stopColor="#73bbff" stopOpacity=".17" />
            <stop offset=".75" stopColor="white" stopOpacity=".9" />
            <stop offset="1" stopColor="#997aff" stopOpacity=".32" />
          </linearGradient>
        </defs>
        <g fill={`url(#${gradient})`}>
          {Array.from({ length: 96 }, (_, k) => {
            const height = 8 + Math.sin(k * .144) ** 4 * (.45 + Math.abs(Math.sin(2.73 * k)) * .55) * 96;
            return <rect key={k} x={140 + k * 11} y={190 - height / 2 - 28 * Math.sin(k * .125)}
              width="4.3" height={height} rx="2.15" />;
          })}
        </g>
        <g stroke="white" strokeWidth=".9" strokeOpacity=".45" fill="none">
          {Array.from({ length: 26 }, (_, k) =>
            <path key={k} d={`M0 ${328+k*2}C365 ${160+k*3},440 ${409+k},662 ${265-k*2} S960 ${112+k*10},1200 ${280-k*5}`} />
          )}
        </g>
      </svg>
      <span className="ling-orbit" />
      <span className="ling-chip"><AudioLines size={32} /></span>
      <span className="ling-chip ling-chip-right"><MessageSquareText size={29} /></span>
      <Sparkle className="absolute left-[24%] top-[14%]" size={19} fill="currentColor" />
      <Sparkle className="absolute right-[12%] top-[22%]" size={29} fill="currentColor" />
      <Sparkle className="absolute left-[16%] bottom-1/4" size={19} fill="currentColor" />
      <Ling pose={pose} size={340} />
    </div>
  );
});
