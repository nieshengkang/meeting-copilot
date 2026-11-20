import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MeetingPage } from '../src/pages/MeetingPage';
import { useConnectionStore } from '../src/stores/connectionStore';

describe('MeetingPage (M1 WS control shell)', () => {
  beforeEach(() => {
    useConnectionStore.setState({
      bridgeAvailable: true,
      wsState: 'connected',
      serverStatus: {
        state: 'idle',
        backend_ready: true,
        ws_connected: true,
        audio_levels: { loopback: 0.0, mic: 0.0 },
        error: null,
      },
      heartbeatLatencyMs: 12,
      lastWsError: null,
      eventLog: [],
    });
  });

  it('triggers control start/pause/stop commands and renders M1 skeleton notice + status snapshot', () => {
    const sendControlSpy = vi.fn();
    useConnectionStore.setState({
      sendControl: sendControlSpy,
    });

    render(<MeetingPage />);

    expect(screen.getByText(/M1 骨架阶段 — 会议页占位壳/)).toBeInTheDocument();
    expect(screen.getByTestId('meeting-state-value')).toHaveTextContent('idle');

    fireEvent.click(screen.getByRole('button', { name: /开始 \(start\)/ }));
    fireEvent.click(screen.getByRole('button', { name: /暂停 \(pause\)/ }));
    fireEvent.click(screen.getByRole('button', { name: /停止 \(stop\)/ }));

    expect(sendControlSpy).toHaveBeenNthCalledWith(1, 'start', 'M1 骨架联调演示会议');
    expect(sendControlSpy).toHaveBeenNthCalledWith(2, 'pause', undefined);
    expect(sendControlSpy).toHaveBeenNthCalledWith(3, 'stop', undefined);
  });

  it('disables control buttons when WebSocket is disconnected', () => {
    useConnectionStore.setState({ wsState: 'disconnected' });
    render(<MeetingPage />);

    expect(screen.getByRole('button', { name: /开始 \(start\)/ })).toBeDisabled();
    expect(screen.getByRole('button', { name: /暂停 \(pause\)/ })).toBeDisabled();
    expect(screen.getByRole('button', { name: /停止 \(stop\)/ })).toBeDisabled();
  });
});
