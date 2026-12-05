import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { SettingsPage } from '../src/pages/SettingsPage';
import { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import { DEFAULT_APP_SETTINGS } from '../src/types/contract';

function jsonRes(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('SettingsPage (M3 audio device dropdowns & Tencent ASR AppID)', () => {
  beforeEach(() => {
    localStorage.clear();
    useSettingsStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: false,
      connection: null,
      appStatus: null,
      wsState: 'disconnected',
      serverStatus: null,
      apiClient: null,
      wsClient: null,
    });
  });

  it('loads GET /api/v1/audio/devices into dropdowns, supports refresh, and shows mock audio notice when is_mock is true', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/api/v1/audio/devices')) {
        return jsonRes({
          outputs: [
            {
              id: 'default',
              name: '跟随系统默认输出设备',
              is_default: true,
              is_loopback: true,
              sample_rate: 48000,
              channels: 2,
            },
            {
              id: 'out_headset',
              name: 'USB 会议耳机 (Loopback)',
              is_default: false,
              is_loopback: true,
              sample_rate: 48000,
              channels: 2,
            },
          ],
          inputs: [
            {
              id: 'default',
              name: '跟随系统默认麦克风',
              is_default: true,
              is_loopback: false,
              sample_rate: 48000,
              channels: 1,
            },
            {
              id: 'mic_usb',
              name: '桌面 USB 麦克风',
              is_default: false,
              is_loopback: false,
              sample_rate: 44100,
              channels: 1,
            },
          ],
          backend: 'mock',
          is_mock: true,
        });
      }
      return jsonRes(DEFAULT_APP_SETTINGS);
    });

    const apiClient = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:54321',
      token: 't'.repeat(64),
      fetchFn: fetchMock,
    });
    useConnectionStore.setState({ apiClient });

    render(<SettingsPage />);

    // Navigate to "音频与采集" category in Master-Detail SettingsPage
    fireEvent.click(screen.getByTestId('settings-nav-audio'));

    await waitFor(() => {
      expect(screen.getByTestId('mock-audio-devices-notice')).toBeInTheDocument();
    });

    const outputSelect = screen.getByLabelText(/系统输出设备/) as HTMLSelectElement;
    const inputSelect = screen.getByLabelText(/麦克风输入设备/) as HTMLSelectElement;

    expect(outputSelect.options.length).toBe(2);
    expect(inputSelect.options.length).toBe(2);

    fireEvent.change(outputSelect, { target: { value: 'out_headset' } });
    fireEvent.change(inputSelect, { target: { value: 'mic_usb' } });

    expect(useSettingsStore.getState().settings.audio.output_device_id).toBe(
      'out_headset',
    );
    expect(useSettingsStore.getState().settings.audio.input_device_id).toBe('mic_usb');

    // Clicking "刷新设备" calls /api/v1/audio/devices again
    const deviceCallsBefore = fetchMock.mock.calls.filter((c) =>
      String(c[0]).endsWith('/api/v1/audio/devices'),
    ).length;
    fireEvent.click(screen.getByTestId('refresh-audio-devices-btn'));

    await waitFor(() => {
      const deviceCallsAfter = fetchMock.mock.calls.filter((c) =>
        String(c[0]).endsWith('/api/v1/audio/devices'),
      ).length;
      expect(deviceCallsAfter).toBe(deviceCallsBefore + 1);
    });
  });

  it('edits and saves non-sensitive Tencent ASR AppID via PUT /api/v1/settings without touching localStorage', async () => {
    let capturedPutBody: unknown = null;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith('/api/v1/audio/devices')) {
        return jsonRes({
          outputs: [
            {
              id: 'default',
              name: 'Realtek 扬声器',
              is_default: true,
              is_loopback: true,
              sample_rate: 48000,
              channels: 2,
            },
          ],
          inputs: [
            {
              id: 'default',
              name: '阵列麦克风',
              is_default: true,
              is_loopback: false,
              sample_rate: 48000,
              channels: 1,
            },
          ],
          backend: 'wasapi',
          is_mock: false,
        });
      }
      if (url.endsWith('/api/v1/settings') && init?.method === 'PUT') {
        capturedPutBody = JSON.parse(String(init.body));
        return jsonRes(capturedPutBody);
      }
      return jsonRes(DEFAULT_APP_SETTINGS);
    });

    const apiClient = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:54321',
      token: 't'.repeat(64),
      fetchFn: fetchMock,
    });
    useConnectionStore.setState({ apiClient });

    render(<SettingsPage />);

    // Enable Advanced Mix-and-Match mode to edit independent Tencent ASR AppID
    fireEvent.click(screen.getByTestId('settings-advanced-mode-toggle'));

    await waitFor(() => {
      expect(screen.getByTestId('asr-app-id-input')).toBeInTheDocument();
    });

    // No mock audio device banner when backend === 'wasapi' and is_mock === false
    expect(screen.queryByTestId('mock-audio-devices-notice')).not.toBeInTheDocument();

    const appIdInput = screen.getByTestId('asr-app-id-input');
    fireEvent.change(appIdInput, { target: { value: '1259876543' } });
    expect(useSettingsStore.getState().settings.asr.app_id).toBe('1259876543');

    fireEvent.click(screen.getByRole('button', { name: /保存更改/ }));

    await waitFor(() => {
      expect(capturedPutBody).not.toBeNull();
    });

    expect((capturedPutBody as { asr: { app_id: string } }).asr.app_id).toBe(
      '1259876543',
    );
    expect(localStorage.length).toBe(0);
  });
});
