import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MeetingPage } from '../src/pages/MeetingPage';
import { SettingsPage } from '../src/pages/SettingsPage';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import {
  DEFAULT_APP_SETTINGS,
  type AppSettings,
  type SpeakerInfo,
  type WsStatusPayload,
} from '../src/types/contract';
import type { LocalCoreApiClient } from '../src/services/apiClient';

const SPEAKER_A: SpeakerInfo = {
  id: 'spk_a',
  name: '产品-周云',
  role: 'other',
  color: '#E5484D',
  is_persistent: true,
  has_voiceprint: true,
  sample_duration_ms: 5200,
};

function settingsWithAudio(): AppSettings {
  return {
    ...DEFAULT_APP_SETTINGS,
    audio: { ...DEFAULT_APP_SETTINGS.audio },
  };
}

describe('Wave 10 speaker diarization UX', () => {
  beforeEach(() => {
    useMeetingStore.getState().reset();
    useSettingsStore.setState({
      settings: settingsWithAudio(),
      hasLoadedSettings: true,
      dirty: false,
      audioDevices: null,
      loadingAudioDevices: false,
      audioDevicesError: null,
    });
    useConnectionStore.setState({
      apiClient: null,
      serverStatus: null,
      wsState: 'connected',
    });
  });

  it('renders diarization telemetry and low-confidence speaker warning', async () => {
    const apiClient = {
      getCurrentMeeting: vi.fn(async () => ({ meeting: null })),
      listSpeakers: vi.fn(async () => []),
      renameSpeaker: vi.fn(),
    } as unknown as LocalCoreApiClient;
    useConnectionStore.setState({
      apiClient,
      serverStatus: {
        state: 'listening',
        backend_ready: true,
        ws_connected: true,
        audio_levels: { loopback: 0.2, mic: 0.1 },
        error: null,
        diarization_backend: 'sherpa_onnx',
      } as WsStatusPayload,
    });
    useMeetingStore.setState({
      meetingId: 'mtg_wave10',
      meetingState: 'listening',
      utterances: [
        {
          utterance_id: 'utt_wave10',
          meeting_id: 'mtg_wave10',
          speaker_id: 'spk_other_2',
          speaker_name: '他人 2',
          speaker_color: '#8E4EC6',
          channel: 'loopback',
          text: '对，加呀。',
          start_ms: 1000,
          end_ms: 1600,
          speaker_confidence: 0.5,
        },
      ],
    });

    render(<MeetingPage />);

    expect(screen.getByTestId('telemetry-diarization')).toHaveTextContent(
      'CAM++ 已启用',
    );
    expect(
      screen.getByTestId('speaker-low-confidence-utt_wave10'),
    ).toHaveTextContent('低置信 50%');
    expect(screen.getByTestId('utterance-utt_wave10')).toHaveClass(
      'border-dashed',
    );
  });

  it('updates rendered speaker names via speaker.updated / utterance.speaker_updated handlers', () => {
    useMeetingStore.setState({
      meetingId: 'mtg_wave10',
      utterances: [
        {
          utterance_id: 'utt_1',
          meeting_id: 'mtg_wave10',
          speaker_id: 'spk_a',
          speaker_name: '他人 1',
          speaker_color: '#E5484D',
          channel: 'loopback',
          text: '第一句',
          start_ms: 0,
          end_ms: 1000,
          speaker_confidence: 0.8,
        },
      ],
    });

    useMeetingStore.getState().handleSpeakerUpdated({
      speaker_id: 'spk_a',
      id: 'spk_a',
      name: '产品-周云',
      speaker_name: '产品-周云',
      color: '#8E4EC6',
      is_persistent: true,
    });
    expect(useMeetingStore.getState().utterances[0].speaker_name).toBe('产品-周云');
    expect(useMeetingStore.getState().utterances[0].speaker_color).toBe('#8E4EC6');

    useMeetingStore.getState().handleUtteranceSpeakerUpdated({
      utterance_id: 'utt_1',
      meeting_id: 'mtg_wave10',
      channel: 'loopback',
      speaker_id: 'spk_b',
      speaker_name: '他人 2',
      speaker_color: '#0EA5E9',
      speaker_confidence: 1,
      text: '第一句',
      start_ms: 0,
      end_ms: 1000,
    });
    expect(useMeetingStore.getState().utterances[0].speaker_id).toBe('spk_b');
    expect(useMeetingStore.getState().utterances[0].speaker_confidence).toBe(1);
  });

  it('shows persisted voiceprint speakers and requires confirmation to clear all in settings', async () => {
    const clearAllSpeakerVoiceprints = vi.fn(async () => ({
      cleared: true,
      speaker_id: null,
      cleared_count: 1,
    }));
    const apiClient = {
      getSettings: vi.fn(async () => settingsWithAudio()),
      getAudioDevices: vi.fn(async () => ({
        outputs: [],
        inputs: [],
        backend: 'mock',
        is_mock: true,
      })),
      updateSettings: vi.fn(async (payload: AppSettings) => payload),
      listSpeakers: vi.fn(async () => [SPEAKER_A]),
      clearAllSpeakerVoiceprints,
      clearSpeakerVoiceprint: vi.fn(),
    } as unknown as LocalCoreApiClient;
    useConnectionStore.setState({ apiClient });

    render(<SettingsPage />);
    fireEvent.click(screen.getByTestId('settings-nav-audio'));

    await waitFor(() => {
      expect(screen.getByTestId('voiceprint-speaker-spk_a')).toBeInTheDocument();
    });
    expect(screen.getByTestId('voiceprint-speaker-spk_a')).toHaveTextContent(
      '产品-周云',
    );

    fireEvent.click(screen.getByRole('button', { name: '声纹与识别' }));
    fireEvent.click(screen.getByTestId('clear-all-voiceprints-btn'));
    expect(clearAllSpeakerVoiceprints).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('confirm-clear-voiceprints-btn'));
    await waitFor(() => {
      expect(clearAllSpeakerVoiceprints).toHaveBeenCalledTimes(1);
    });
  });
});
