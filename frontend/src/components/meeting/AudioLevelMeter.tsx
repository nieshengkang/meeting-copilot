import { clampAudioLevel } from '../../stores/meetingStore';
import { cn } from '../ui';

export interface AudioLevelMeterProps {
  loopbackLevel: number;
  micLevel: number;
  micEnabled: boolean;
  compact?: boolean;
}

const LOOPBACK_PATTERN = [0.45, 0.72, 0.36, 0.92, 0.65, 0.42, 0.84, 0.58, 0.34, 0.25] as const;
const MIC_PATTERN = [0.38, 0.54, 0.82, 0.66, 0.36, 0.9, 0.48, 0.28, 0.4, 0.24] as const;
const BAR_XS = [1, 5.5, 10, 14.5, 19, 23.5, 28, 32.5, 37, 41.5] as const;

function computeEqualizerBars(
  pattern: readonly number[],
  level: number,
  muted = false,
): Array<{ x: number; y: number; height: number; active: boolean }> {
  const clamped = muted ? 0 : clampAudioLevel(level);
  const activeCount = muted
    ? 0
    : clamped <= 0.02
      ? 2
      : Math.min(10, Math.max(2, Math.round(2 + clamped * 8)));

  return BAR_XS.map((x, idx) => {
    const base = pattern[idx] ?? 0.4;
    const scale = muted ? 0.28 : 0.38 + clamped * 0.62;
    const height = Math.max(3.5, Math.min(14, Number((base * 14 * scale + 1.8).toFixed(1))));
    const y = Number((16 - height).toFixed(1));
    return {
      x,
      y,
      height,
      active: idx < activeCount,
    };
  });
}

/**
 * Xiaoqi Screen 01 — Dual 10-bar rounded SVG equalizer (`系统声卡` & `麦克风`)
 * preserving `dual-audio-level-meter`, `audio-level-loopback`, `audio-level-mic`,
 * and `role="progressbar"` telemetry contracts.
 */
export function AudioLevelMeter({
  loopbackLevel,
  micLevel,
  micEnabled,
  compact = false,
}: AudioLevelMeterProps) {
  const loopbackPct = Math.round(clampAudioLevel(loopbackLevel) * 100);
  const micPct = micEnabled ? Math.round(clampAudioLevel(micLevel) * 100) : 0;

  const loopbackBars = computeEqualizerBars(LOOPBACK_PATTERN, loopbackLevel, false);
  const micBars = computeEqualizerBars(MIC_PATTERN, micLevel, !micEnabled);

  return (
    <div
      className="flex shrink-0 items-center gap-[8px]"
      data-testid="dual-audio-level-meter"
      title={`系统声卡 ${loopbackPct}% · 麦克风 ${micEnabled ? `${micPct}%` : '已静音'}`}
    >
      <div
        className="flex flex-col items-center justify-center gap-1 px-1 xl:flex-row-reverse xl:gap-2"
        role="progressbar"
        aria-label="他人音量"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={loopbackPct}
        data-testid="audio-level-loopback"
      >
        <svg width="46" height="16" viewBox="0 0 46 16" fill="none" aria-hidden="true">
          {loopbackBars.map((bar, idx) => (
            <rect
              key={`lb-${idx}`}
              x={bar.x}
              y={bar.y}
              width="2.5"
              height={bar.height}
              rx="1"
              fill={bar.active ? '#10B981' : '#CBD5E1'}
            />
          ))}
        </svg>
        {!compact ? (
          <span className="whitespace-nowrap text-[11px] font-medium text-ink-secondary xl:text-[13px]">
            系统声
          </span>
        ) : null}
      </div>

      <div
        className={cn(
          'flex flex-col items-center justify-center gap-1 px-1 xl:flex-row-reverse xl:gap-2',
          !micEnabled && 'opacity-45',
        )}
        role="progressbar"
        aria-label="我音量"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={micPct}
        data-testid="audio-level-mic"
      >
        <svg width="46" height="16" viewBox="0 0 46 16" fill="none" aria-hidden="true">
          {micBars.map((bar, idx) => (
            <rect
              key={`mic-${idx}`}
              x={bar.x}
              y={bar.y}
              width="2.5"
              height={bar.height}
              rx="1"
              fill={micEnabled && bar.active ? '#3B82F6' : '#CBD5E1'}
            />
          ))}
        </svg>
        {!compact ? (
          <span className="whitespace-nowrap text-[11px] font-medium text-ink-secondary xl:text-[13px]">
            {micEnabled ? '麦克风' : '已静音'}
          </span>
        ) : null}
      </div>
    </div>
  );
}
