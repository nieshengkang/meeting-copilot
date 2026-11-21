import { Mic, MicOff, Volume2 } from 'lucide-react';
import { clampAudioLevel } from '../../stores/meetingStore';

export interface AudioLevelMeterProps {
  loopbackLevel: number;
  micLevel: number;
  micEnabled: boolean;
}

function MeterBar({
  level,
  colorClass,
  testId,
  label,
  muted = false,
}: {
  level: number;
  colorClass: string;
  testId: string;
  label: string;
  muted?: boolean;
}) {
  const clamped = muted ? 0 : clampAudioLevel(level);
  const percent = Math.round(clamped * 100);

  return (
    <div
      className="h-2 w-16 overflow-hidden rounded-full bg-slate-200"
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent}
      data-testid={testId}
    >
      <div
        className={`h-full rounded-full transition-all duration-100 ${colorClass}`}
        style={{ width: `${percent}%` }}
      />
    </div>
  );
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
      className="flex items-center gap-3 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs"
      data-testid="dual-audio-level-meter"
    >
      <div className="flex items-center gap-1.5" title={`他人（Loopback）音量：${loopbackPct}%`}>
        <Volume2 className="h-3.5 w-3.5 text-blue-600" />
        <span className="font-medium text-slate-700">🔊 他人</span>
        <MeterBar
          level={loopbackLevel}
          colorClass="bg-blue-600"
          testId="audio-level-loopback"
          label="他人音量"
        />
        <span className="w-7 text-right font-mono text-[10px] text-slate-500">
          {loopbackPct}%
        </span>
      </div>

      <span className="h-3.5 w-px bg-slate-200" aria-hidden="true" />

      <div
        className={`flex items-center gap-1.5 ${micEnabled ? '' : 'opacity-60'}`}
        title={micEnabled ? `我（麦克风）音量：${micPct}%` : '麦克风通道已关闭'}
      >
        {micEnabled ? (
          <Mic className="h-3.5 w-3.5 text-emerald-600" />
        ) : (
          <MicOff className="h-3.5 w-3.5 text-slate-400" />
        )}
        <span className="font-medium text-slate-700">🎤 我</span>
        <MeterBar
          level={micLevel}
          colorClass={micEnabled ? 'bg-emerald-600' : 'bg-slate-400'}
          testId="audio-level-mic"
          label="我音量"
          muted={!micEnabled}
        />
        <span className="w-7 text-right font-mono text-[10px] text-slate-500">
          {micEnabled ? `${micPct}%` : '关'}
        </span>
      </div>
    </div>
  );
}
