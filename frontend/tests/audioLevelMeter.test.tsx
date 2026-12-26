import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AudioLevelMeter } from '../src/components/meeting/AudioLevelMeter';

const defaults = {
  loopbackLevel: 0.68,
  micLevel: 0.25,
  micEnabled: true,
  connected: true,
  listening: true,
  lastStatusAtMs: null,
};
const meter = (channel: 'loopback' | 'mic') => screen.getByTestId('audio-level-' + channel);
const state = (channel: 'loopback' | 'mic') => meter(channel).closest('[data-state]');

describe('Dual audio feedback', () => {
  afterEach(() => vi.useRealTimers());

  it('shows independent levels and only toggles the mic when the mic control is pressed', () => {
    const toggle = vi.fn();
    const { rerender } = render(<AudioLevelMeter {...defaults} onToggleMic={toggle} />);
    expect(state('loopback')).toHaveAttribute('data-state', 'active');
    expect(state('mic')).toHaveAttribute('data-state', 'active');
    expect(state('loopback')).toHaveAttribute('data-live', 'false');
    fireEvent.click(screen.getByText('系统声'));
    expect(toggle).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '关闭麦克风' }));
    expect(toggle).toHaveBeenCalledTimes(1);
    rerender(<AudioLevelMeter {...defaults} micEnabled={false} onToggleMic={toggle} />);
    expect(state('mic')).toHaveAttribute('data-state', 'muted');
    expect(meter('mic')).toHaveAttribute('aria-valuenow', '0');
    expect(meter('loopback')).toHaveAttribute('aria-valuenow', '68');
    expect(screen.getByRole('button', { name: '开启麦克风' })).toHaveAttribute('aria-pressed', 'false');
  });

  it('ignores the noise floor and rejects non-finite samples in the compact layout', () => {
    const { rerender } = render(<AudioLevelMeter {...defaults} compact loopbackLevel={0.0049} micLevel={0.005} />);
    expect(state('loopback')).toHaveAttribute('data-state', 'quiet');
    expect(state('mic')).toHaveAttribute('data-state', 'active');
    expect(screen.queryByRole('button')).toBeNull();
    rerender(<AudioLevelMeter {...defaults} compact loopbackLevel={Number.NaN} micLevel={2} />);
    expect(meter('loopback')).toHaveAttribute('aria-valuenow', '0');
    expect(meter('mic')).toHaveAttribute('aria-valuenow', '100');
  });

  it('stops both channels on pause or disconnect, even with non-zero cached samples', () => {
    const { rerender } = render(<AudioLevelMeter {...defaults} listening={false} />);
    expect(state('loopback')).toHaveAttribute('data-state', 'stopped');
    expect(meter('mic')).toHaveAttribute('aria-valuenow', '0');
    rerender(<AudioLevelMeter {...defaults} connected={false} />);
    expect(meter('loopback')).toHaveAttribute('aria-valuenow', '0');
    expect(state('mic')).toHaveAttribute('data-state', 'stopped');
  });

  it('renews activity on a fresh status, falls silent on timeout and recovers on the next sample', () => {
    vi.useFakeTimers();
    const { rerender, unmount } = render(<AudioLevelMeter {...defaults} lastStatusAtMs={Date.now()} />);
    expect(state('mic')).toHaveAttribute('data-live', 'true');
    act(() => { vi.advanceTimersByTime(600); });
    rerender(<AudioLevelMeter {...defaults} lastStatusAtMs={Date.now()} />);
    act(() => { vi.advanceTimersByTime(300); });
    expect(state('loopback')).toHaveAttribute('data-live', 'true');
    act(() => { vi.advanceTimersByTime(550); });
    expect(state('mic')).toHaveAttribute('data-live', 'false');
    expect(meter('loopback')).toHaveAttribute('aria-valuenow', '0');
    rerender(<AudioLevelMeter {...defaults} lastStatusAtMs={Date.now()} />);
    expect(state('mic')).toHaveAttribute('data-live', 'true');
    unmount();
    expect(vi.getTimerCount()).toBe(0);
  });
});
