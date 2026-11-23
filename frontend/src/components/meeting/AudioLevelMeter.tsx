import { Mic, MicOff, Volume2 } from 'lucide-react';
import { clampAudioLevel } from '../../stores/meetingStore';
import { cn } from '../ui';

export interface AudioLevelMeterProps {
  loopbackLevel: number;
  micLevel: number;
  micEnabled: boolean;
  compact?: boolean;
}

function MeterBar({
  level,
  colorClass,
  testId,
  label,
  muted = false,
  compact = false,
}: {
  level: number;
  colorClass: string;
  testId: string;
  label: string;
  muted?: boolean;
  compact?: boolean;
}) {
  const clamped = muted ? 0 : clampAudioLevel(level);
  const percent = Math.round(clamped * 100);

  return (
    <div
      className={cn(
        'h-1.5 overflow-hidden rounded-full bg-hairline',
        compact ? 'w-11' : 'w-14',
      )}
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent}
      data-testid={testId}
    >
      <div
        className={cn('h-full rounded-full transition-all duration-100', colorClass)}
        style={{ width: `${percent}%` }}
      />
    </div>
  );
}

export function AudioLevelMeter({
  loopbackLevel,
  micLevel,
  micEnabled,
  compact = false,
}: AudioLevelMeterProps) {
  const loopbackPct = Math.round(clampAudioLevel(loopbackLevel) * 100);
  const micPct = micEnabled ? Math.round(clampAudioLevel(micLevel) * 100) : 0;

  return (
    <div
      className="flex shrink-0 items-center gap-2.5 rounded-lg border border-hairline bg-subtle/75 px-2.5 py-1 text-xs"
      data-testid="dual-audio-level-meter"
    >
      <div
        className="flex items-center gap-1.5"
        title={`他人（Loopback）音量：${loopbackPct}%`}
      >
        <Volume2 className="h-3.5 w-3.5 text-brand dark:text-brand-hover" />
        <span className="hidden text-[11px] font-medium text-ink-secondary xl:inline">
          他人
        </span>
        <MeterBar
          level={loopbackLevel}
          colorClass="bg-brand"
          testId="audio-level-loopback"
          label="他人音量"
          compact={compact}
        />
        <span className="tabular-nums-strict w-7 text-right font-mono text-[10px] text-ink-muted">
          {loopbackPct}%
        </span>
      </div>

      <span className="h-3 w-px bg-hairline" aria-hidden="true" />

      <div
        className={cn('flex items-center gap-1.5', !micEnabled && 'opacity-55')}
        title={micEnabled ? `我（麦克风）音量：${micPct}%` : '麦克风通道已关闭'}
      >
        {micEnabled ? (
          <Mic className="h-3.5 w-3.5 text-status-success" />
        ) : (
          <MicOff className="h-3.5 w-3.5 text-ink-muted" />
        )}
        <span className="hidden text-[11px] font-medium text-ink-secondary xl:inline">
          我
        </span>
        <MeterBar
          level={micLevel}
          colorClass={micEnabled ? 'bg-status-success' : 'bg-ink-muted'}
          testId="audio-level-mic"
          label="我音量"
          muted={!micEnabled}
          compact={compact}
        />
        <span className="tabular-nums-strict w-7 text-right font-mono text-[10px] text-ink-muted">
          {micEnabled ? `${micPct}%` : '关'}
        </span>
      </div>
    </div>
  );
}
