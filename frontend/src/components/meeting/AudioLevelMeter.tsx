import { clampAudioLevel } from '../../stores/meetingStore';
import { cn } from '../ui';

export interface AudioLevelMeterProps {
  loopbackLevel: number;
  micLevel: number;
  micEnabled: boolean;
  compact?: boolean;
}

const LOOPBACK_BASE_HEIGHTS = [8, 16, 11, 18] as const;
const MIC_BASE_HEIGHTS = [9, 14, 7] as const;

function computeBarHeight(baseHeight: number, level: number, muted = false): number {
  if (muted) {
    return 4;
  }
  const clamped = clampAudioLevel(level);
  if (clamped <= 0.01) {
    return Math.max(4, Math.round(baseHeight * 0.45));
  }
  const scale = 0.55 + clamped * 0.75;
  return Math.max(4, Math.min(20, Math.round(baseHeight * scale)));
}

export function AudioLevelMeter({
  loopbackLevel,
  micLevel,
  micEnabled,
}: AudioLevelMeterProps) {
  const loopbackPct = Math.round(clampAudioLevel(loopbackLevel) * 100);
  const micPct = micEnabled ? Math.round(clampAudioLevel(micLevel) * 100) : 0;

  return (
    <div
      className="flex h-[20px] shrink-0 items-center gap-[3px]"
      data-testid="dual-audio-level-meter"
      title={`他人音量 ${loopbackPct}% · 我音量 ${micEnabled ? `${micPct}%` : '已静音'}`}
    >
      <div
        className="flex items-center gap-[3px]"
        role="progressbar"
        aria-label="他人音量"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={loopbackPct}
        data-testid="audio-level-loopback"
      >
        {LOOPBACK_BASE_HEIGHTS.map((baseH, idx) => (
          <span
            key={`lb-${idx}`}
            className="w-[3px] shrink-0 rounded-[2px] bg-speaker-teal transition-[height] duration-100"
            style={{ height: `${computeBarHeight(baseH, loopbackLevel)}px` }}
          />
        ))}
      </div>

      <div
        className={cn('flex items-center gap-[3px]', !micEnabled && 'opacity-40')}
        role="progressbar"
        aria-label="我音量"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={micPct}
        data-testid="audio-level-mic"
      >
        {MIC_BASE_HEIGHTS.map((baseH, idx) => (
          <span
            key={`mic-${idx}`}
            className={cn(
              'w-[3px] shrink-0 rounded-[2px] transition-[height] duration-100',
              micEnabled ? 'bg-brand' : 'bg-ink-muted',
            )}
            style={{ height: `${computeBarHeight(baseH, micLevel, !micEnabled)}px` }}
          />
        ))}
      </div>
    </div>
  );
}
