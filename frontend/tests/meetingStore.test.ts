import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import {
  formatDurationMs,
  useMeetingStore,
  validateReplayFile,
} from '../src/stores/meetingStore';

describe('meetingStore (M3 real-time transcript, speaker rename, consent gate & replay)', () => {
  beforeEach(() => {
    localStorage.clear();
    useMeetingStore.getState().reset();
  });

  it('formats HH:MM:SS timestamps and validates replay files (.wav/.json <= 50MB)', () => {
    expect(formatDurationMs(0)).toBe('00:00:00');
    expect(formatDurationMs(201_000)).toBe('00:03:21');
    expect(formatDurationMs(3_661_000)).toBe('01:01:01');
    expect(formatDurationMs(-500)).toBe('00:00:00');

    expect(validateReplayFile({ name: 'demo.wav', size: 1024 }).valid).toBe(true);
    expect(validateReplayFile({ name: 'script.JSON', size: 512 }).valid).toBe(true);
    expect(validateReplayFile({ name: 'audio.mp3', size: 1024 })).toMatchObject({
      valid: false,
      code: 'UNSUPPORTED_AUDIO_FORMAT',
    });
    expect(
      validateReplayFile({ name: 'huge.wav', size: 51 * 1024 * 1024 }),
    ).toMatchObject({
      valid: false,
      code: 'FILE_TOO_LARGE',
    });
  });

  it('maintains independent partials per channel, transitions partial -> final, sorts by start_ms and dedupes by utterance_id', () => {
    const store = useMeetingStore.getState();

    // Two channels produce partials concurrently
    store.handleTranscriptPartial({
      meeting_id: 'mtg_1',
      channel: 'loopback',
      speaker_id: 'spk_other',
      speaker_name: '他人',
      speaker_color: '#2563eb',
      text: '积分过期改成滚动',
      start_ms: 5000,
      is_mock: true,
    });
    store.handleTranscriptPartial({
      meeting_id: 'mtg_1',
      channel: 'mic',
      speaker_id: 'spk_self',
      speaker_name: '我',
      speaker_color: '#059669',
      text: '存量积分怎么处理',
      start_ms: 6000,
      is_mock: true,
    });

    expect(useMeetingStore.getState().partialsByChannel.loopback?.text).toBe(
      '积分过期改成滚动',
    );
    expect(useMeetingStore.getState().partialsByChannel.mic?.text).toBe(
      '存量积分怎么处理',
    );
    expect(useMeetingStore.getState().isMock).toBe(true);

    // Finalizing loopback clears loopback partial but preserves mic partial
    store.handleTranscriptFinal({
      utterance_id: 'utt_2',
      meeting_id: 'mtg_1',
      channel: 'loopback',
      speaker_id: 'spk_other',
      speaker_name: '他人',
      speaker_color: '#2563eb',
      text: '积分过期改成滚动12个月。',
      start_ms: 5000,
      end_ms: 6500,
      is_mock: true,
    });

    expect(useMeetingStore.getState().partialsByChannel.loopback).toBeUndefined();
    expect(useMeetingStore.getState().partialsByChannel.mic?.text).toBe(
      '存量积分怎么处理',
    );

    // Out-of-order earlier utterance + duplicate utterance_id push
    store.handleTranscriptFinal({
      utterance_id: 'utt_1',
      meeting_id: 'mtg_1',
      channel: 'loopback',
      speaker_id: 'spk_other',
      speaker_name: '他人',
      speaker_color: '#2563eb',
      text: '今天评审会员积分V3。',
      start_ms: 1000,
      end_ms: 2500,
    });
    store.handleTranscriptFinal({
      utterance_id: 'utt_2',
      meeting_id: 'mtg_1',
      channel: 'loopback',
      speaker_id: 'spk_other',
      speaker_name: '他人',
      speaker_color: '#2563eb',
      text: '积分过期改成滚动12个月（更新）。',
      start_ms: 5000,
      end_ms: 6600,
    });

    const utterances = useMeetingStore.getState().utterances;
    expect(utterances).toHaveLength(2);
    expect(utterances.map((u) => u.utterance_id)).toEqual(['utt_1', 'utt_2']);
    expect(utterances[1].text).toBe('积分过期改成滚动12个月（更新）。');
  });

  it('renames speaker via API and synchronizes speaker_name across utterances and active partials', async () => {
    const store = useMeetingStore.getState();
    store.handleTranscriptFinal({
      utterance_id: 'utt_1',
      meeting_id: 'mtg_1',
      channel: 'loopback',
      speaker_id: 'spk_other',
      speaker_name: '他人',
      speaker_color: '#2563eb',
      text: '规则一如下。',
      start_ms: 1000,
      end_ms: 2000,
    });
    store.handleTranscriptPartial({
      meeting_id: 'mtg_1',
      channel: 'loopback',
      speaker_id: 'spk_other',
      speaker_name: '他人',
      speaker_color: '#2563eb',
      text: '规则二正在说',
      start_ms: 3000,
    });

    const renameSpy = vi.fn(async () => ({
      id: 'spk_other',
      name: '产品-张三',
      color: '#2563eb',
    }));
    const apiClient = { renameSpeaker: renameSpy } as unknown as LocalCoreApiClient;

    await useMeetingStore.getState().renameSpeaker(apiClient, 'spk_other', '产品-张三');

    expect(renameSpy).toHaveBeenCalledWith('spk_other', '产品-张三');
    expect(useMeetingStore.getState().utterances[0].speaker_name).toBe('产品-张三');
    expect(useMeetingStore.getState().partialsByChannel.loopback?.speaker_name).toBe(
      '产品-张三',
    );
  });

  it('gates first start behind privacy compliance modal without storing secrets in localStorage', () => {
    const sendControl = vi.fn();
    useMeetingStore.getState().setMeetingTitle('会员积分 V3');

    // First click opens compliance modal, does NOT emit start
    const startedFirst = useMeetingStore.getState().requestStartListening(sendControl);
    expect(startedFirst).toBe(false);
    expect(useMeetingStore.getState().privacyModalOpen).toBe(true);
    expect(sendControl).not.toHaveBeenCalled();

    // Confirming closes modal, records non-sensitive in-memory consent, and sends start
    useMeetingStore.getState().confirmPrivacyConsent(sendControl);
    expect(useMeetingStore.getState().privacyModalOpen).toBe(false);
    expect(useMeetingStore.getState().privacyConsentAccepted).toBe(true);
    expect(sendControl).toHaveBeenCalledTimes(1);
    expect(sendControl).toHaveBeenCalledWith('start', {
      meeting_title: '会员积分 V3',
      mic_enabled: true,
    });
    expect(localStorage.length).toBe(0);

    // After the start is acknowledged by a status event, a later start sends immediately
    // without reopening the consent modal (M21-FE-001 keeps the in-flight duplicate lock).
    useMeetingStore.getState().handleStatusEvent({
      state: 'listening',
      backend_ready: true,
      ws_connected: true,
      audio_levels: { loopback: 0, mic: 0 },
      error: null,
      meeting_id: 'mtg_consent_1',
      meeting_title: '会员积分 V3',
    });
    useMeetingStore.getState().handleStatusEvent({
      state: 'idle',
      backend_ready: true,
      ws_connected: true,
      audio_levels: { loopback: 0, mic: 0 },
      error: null,
    });
    const startedSecond = useMeetingStore.getState().requestStartListening(sendControl);
    expect(startedSecond).toBe(true);
    expect(useMeetingStore.getState().privacyModalOpen).toBe(false);
    expect(sendControl).toHaveBeenCalledTimes(2);
  });

  it('handles silence warning, audio level clamping, meeting switch, hydration and replay upload', async () => {
    const store = useMeetingStore.getState();

    store.handleStatusEvent({
      state: 'listening',
      backend_ready: true,
      ws_connected: true,
      meeting_id: 'mtg_a',
      meeting_title: '评审 A',
      elapsed_ms: 61_000,
      source_mode: 'mock',
      is_mock: true,
      mic_enabled: true,
      silence_warning: true,
      audio_levels: { loopback: 1.5, mic: -0.2 },
      asr_status: { loopback: 'connected', mic: 'connected' },
      error: null,
    });

    expect(useMeetingStore.getState().silenceWarning).toBe(true);
    expect(useMeetingStore.getState().audioLevels).toEqual({ loopback: 1, mic: 0 });
    expect(useMeetingStore.getState().isMock).toBe(true);

    // Replay upload clears previous meeting state and sets replay notice
    const replaySpy = vi.fn(async () => ({
      meeting_id: 'mtg_replay_9',
      source_mode: 'replay',
      is_mock: true,
      frame_count: 80,
      duration_ms: 3200,
    }));
    const apiClient = {
      startReplayMeeting: replaySpy,
      getCurrentMeeting: vi.fn(async () => ({
        meeting: {
          id: 'mtg_replay_9',
          title: '回放会议',
          status: 'ended',
          source_mode: 'replay',
          duration_s: 3.2,
          is_mock: true,
        },
      })),
      getMeetingUtterances: vi.fn(async () => [
        {
          utterance_id: 'utt_h1',
          meeting_id: 'mtg_replay_9',
          speaker_id: 'spk_other',
          speaker_name: '他人',
          speaker_color: '#2563eb',
          channel: 'loopback' as const,
          text: '历史回拉内容',
          start_ms: 500,
          end_ms: 1500,
        },
      ]),
    } as unknown as LocalCoreApiClient;

    const jsonFile = new File(['[]'], 'script.json', { type: 'application/json' });
    const replayRes = await useMeetingStore.getState().startReplay(apiClient, jsonFile, {
      meetingTitle: '回放会议',
      speed: 10,
    });

    expect(replayRes.meeting_id).toBe('mtg_replay_9');
    expect(useMeetingStore.getState().replayNotice).toContain('mtg_replay_9');

    // Hydrate restores persisted utterances
    await useMeetingStore.getState().hydrateCurrentMeeting(apiClient);
    expect(useMeetingStore.getState().utterances).toHaveLength(1);
    expect(useMeetingStore.getState().utterances[0].text).toBe('历史回拉内容');
  });
});
