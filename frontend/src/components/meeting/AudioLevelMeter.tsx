import { useEffect, useState, type CSSProperties } from 'react';
import { Mic, MicOff, Volume2 } from 'lucide-react';
import { clampAudioLevel } from '../../stores/meetingStore';
import './audioLevelMeter.css';

export interface AudioLevelMeterProps {
  loopbackLevel: number;
  micLevel: number;
  micEnabled: boolean;
  listening: boolean;
  connected: boolean;
  /** Null for a static snapshot, e.g. the design preview. */
  lastStatusAtMs: number | null;
  onToggleMic?: () => void;
  compact?: boolean;
}

// The backend publishes RMS about every 150 ms. A missing stream must not look live.
const STALE_AFTER_MS = 850;
const LEVEL_FLOOR = 0.005;
const ENVELOPE = [0.21, 0.42, 0.84, 0.54, 1, 0.68, 0.32, 0.61, 0.24];

type ChannelProps = {
  source: 'loopback' | 'mic';
  level: number;
  muted?: boolean;
  stopped: boolean;
  live: boolean;
  compact: boolean;
  onToggleMic?: () => void;
};

function Channel({ source, level, muted, stopped, live, compact, onToggleMic }: ChannelProps) {
  const isMic = source === 'mic';
  const volume = stopped || muted ? 0 : clampAudioLevel(level);
  const percent = Math.round(volume * 100);
  const audible = volume >= LEVEL_FLOOR;
  // Log compression keeps ordinary speech legible without changing the reported percentage.
  const energy = audible ? Math.log1p(volume * 180) / Math.log(181) : 0;
  const label = isMic ? (muted ? '已静音' : '麦克风') : '系统声';
  const Icon = isMic ? (muted ? MicOff : Mic) : Volume2;
  const action = muted ? '开启麦克风' : '关闭麦克风';
  const status = muted ? '已静音' : stopped ? '无实时信号' : `${percent}%`;
  const face = (
    <>
      <span className="mc-audio-icon" aria-hidden="true">
        <Icon size={compact ? 13 : 16} strokeWidth={2} />
      </span>
      {!compact && <span className="mc-audio-label">{label}</span>}
    </>
  );
  return (
    <div
      className="mc-audio-channel"
      data-source={source}
      data-state={muted ? 'muted' : stopped ? 'stopped' : audible ? 'active' : 'quiet'}
      data-live={live && audible}
      style={{ '--energy': energy } as CSSProperties}
      title={`${isMic ? '麦克风' : '系统声'} · ${status}${onToggleMic ? ' · 点击' + action : ''}`}
    >
      {onToggleMic ? (
        <button type="button" className="mc-audio-toggle" data-testid="meeting-mic-toggle-btn"
          onClick={onToggleMic} aria-label={action} aria-pressed={!muted}>
          {face}
        </button>
      ) : (
        <span className="mc-audio-source">{face}</span>
      )}
      <span
        role="progressbar"
        className="mc-audio-bars"
        data-testid={`audio-level-${source}`}
        aria-label={isMic ? '我音量' : '他人音量'}
        aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent} aria-valuetext={status}
      >
        {ENVELOPE.map((amplitude, index) => (
          <i key={index} style={{
            '--amplitude': amplitude,
            '--lag': `${Math.abs(4 - index) * 21}ms`,
          } as CSSProperties} />
        ))}
      </span>
    </div>
  );
}

export function AudioLevelMeter({
  loopbackLevel, micLevel, micEnabled, compact = false,
  lastStatusAtMs, listening, connected, onToggleMic,
}: AudioLevelMeterProps) {
  const enabled = listening && connected;
  const [expired, setExpired] = useState<number | null>(null);
  useEffect(() => {
    if (!enabled || lastStatusAtMs == null) return;
    const remaining = STALE_AFTER_MS - (Date.now() - lastStatusAtMs);
    if (remaining <= 0) return;
    const timeout = window.setTimeout(() => setExpired(lastStatusAtMs), remaining);
    return () => window.clearTimeout(timeout);
  }, [enabled, lastStatusAtMs]);

  const stale = lastStatusAtMs != null &&
    (lastStatusAtMs === expired || Date.now() - lastStatusAtMs >= STALE_AFTER_MS);
  const shared = { stopped: !enabled || stale, live: lastStatusAtMs != null, compact };
  return (
    <div className="mc-audio-meter" data-compact={compact} data-testid="dual-audio-level-meter">
      <Channel {...shared} source="loopback" level={loopbackLevel} />
      <Channel {...shared} source="mic" level={micLevel} muted={!micEnabled} onToggleMic={onToggleMic} />
    </div>
  );
}
