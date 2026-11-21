import { create } from 'zustand';
import { ApiClientError, type LocalCoreApiClient } from '../services/apiClient';
import type { SendControlOptions } from '../services/wsClient';
import {
  REPLAY_ALLOWED_FILE_EXTENSIONS,
  REPLAY_MAX_FILE_SIZE_BYTES,
  type AsrChannelStatus,
  type AudioChannel,
  type ControlAction,
  type MeetingSourceMode,
  type MeetingState,
  type MeetingUtterance,
  type ReplayMeetingOptions,
  type ReplayMeetingResponse,
  type SpeakerInfo,
  type WsErrorPayload,
  type WsStatusPayload,
  type WsTranscriptFinalPayload,
  type WsTranscriptPartialPayload,
} from '../types/contract';

export type SendControlFn = (
  action: ControlAction,
  meetingTitleOrOptions?: string | SendControlOptions,
) => void;

export interface ReplayFileValidationResult {
  valid: boolean;
  code?: 'UNSUPPORTED_AUDIO_FORMAT' | 'FILE_TOO_LARGE';
  message?: string;
}

export function formatDurationMs(ms: number): string {
  const safeMs = Number.isFinite(ms) && ms > 0 ? Math.floor(ms) : 0;
  const totalSeconds = Math.floor(safeMs / 1000);
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  return [hours, minutes, seconds].map((n) => String(n).padStart(2, '0')).join(':');
}

export function clampAudioLevel(level: number | undefined): number {
  if (typeof level !== 'number' || !Number.isFinite(level)) {
    return 0;
  }
  return Math.min(1, Math.max(0, level));
}

export function validateReplayFile(
  file: Pick<File, 'name' | 'size'>,
): ReplayFileValidationResult {
  const lowerName = file.name.trim().toLowerCase();
  const hasAllowedExt = REPLAY_ALLOWED_FILE_EXTENSIONS.some((ext) =>
    lowerName.endsWith(ext),
  );
  if (!hasAllowedExt) {
    return {
      valid: false,
      code: 'UNSUPPORTED_AUDIO_FORMAT',
      message: `不支持的模拟音频格式「${file.name}」，仅支持 PCM .wav 或 .json 剧本文件`,
    };
  }
  if (file.size > REPLAY_MAX_FILE_SIZE_BYTES) {
    const sizeMb = (file.size / (1024 * 1024)).toFixed(1);
    return {
      valid: false,
      code: 'FILE_TOO_LARGE',
      message: `文件「${file.name}」大小 ${sizeMb} MB，超过 50 MB 上限`,
    };
  }
  return { valid: true };
}

export function sortAndDedupeUtterances(items: MeetingUtterance[]): MeetingUtterance[] {
  const byId = new Map<string, MeetingUtterance>();
  for (const item of items) {
    byId.set(item.utterance_id, item);
  }
  return Array.from(byId.values()).sort((a, b) => {
    if (a.start_ms !== b.start_ms) {
      return a.start_ms - b.start_ms;
    }
    if (a.end_ms !== b.end_ms) {
      return a.end_ms - b.end_ms;
    }
    return a.utterance_id.localeCompare(b.utterance_id);
  });
}

function formatError(err: unknown): string {
  if (err instanceof ApiClientError) {
    return `[${err.code}] ${err.message}`;
  }
  return err instanceof Error ? err.message : String(err);
}

function normalizeSourceMode(value: string | null | undefined): MeetingSourceMode | null {
  if (value === 'live' || value === 'replay' || value === 'mock') {
    return value;
  }
  return null;
}

export interface MeetingStoreState {
  meetingId: string | null;
  meetingTitle: string;
  meetingState: MeetingState;
  elapsedMs: number;
  lastStatusAtMs: number | null;
  sourceMode: MeetingSourceMode | null;
  isMock: boolean;
  micEnabled: boolean;
  silenceWarning: boolean;
  audioLevels: {
    loopback: number;
    mic: number;
  };
  asrStatus: {
    loopback: AsrChannelStatus;
    mic: AsrChannelStatus;
  };

  partialsByChannel: Partial<Record<AudioChannel, WsTranscriptPartialPayload>>;
  utterances: MeetingUtterance[];
  loadingHistory: boolean;
  renamingSpeakerId: string | null;

  // Non-sensitive in-memory privacy compliance consent gate (NEVER persists secrets)
  privacyConsentAccepted: boolean;
  privacyModalOpen: boolean;
  pendingStartOptions: SendControlOptions | null;

  // Audio/script replay upload state
  replaying: boolean;
  replayNotice: string | null;
  replayError: string | null;

  lastError: string | null;

  reset: () => void;
  setMeetingTitle: (title: string) => void;
  setMicEnabledLocal: (enabled: boolean) => void;
  clearError: () => void;
  clearReplayFeedback: () => void;

  handleStatusEvent: (payload: WsStatusPayload) => void;
  handleTranscriptPartial: (payload: WsTranscriptPartialPayload) => void;
  handleTranscriptFinal: (payload: WsTranscriptFinalPayload) => void;
  handleWsError: (payload: WsErrorPayload) => void;

  hydrateCurrentMeeting: (apiClient: LocalCoreApiClient) => Promise<void>;
  loadUtterances: (
    apiClient: LocalCoreApiClient,
    meetingId: string,
  ) => Promise<MeetingUtterance[]>;
  renameSpeaker: (
    apiClient: LocalCoreApiClient,
    speakerId: string,
    newName: string,
  ) => Promise<SpeakerInfo>;

  requestStartListening: (
    sendControl: SendControlFn,
    options?: SendControlOptions,
  ) => boolean;
  confirmPrivacyConsent: (sendControl: SendControlFn) => void;
  cancelPrivacyConsent: () => void;
  toggleMic: (sendControl: SendControlFn | null) => void;

  startReplay: (
    apiClient: LocalCoreApiClient,
    file: File,
    options?: ReplayMeetingOptions,
  ) => Promise<ReplayMeetingResponse>;
}

const INITIAL_STATE = {
  meetingId: null as string | null,
  meetingTitle: '',
  meetingState: 'idle' as MeetingState,
  elapsedMs: 0,
  lastStatusAtMs: null as number | null,
  sourceMode: null as MeetingSourceMode | null,
  isMock: false,
  micEnabled: true,
  silenceWarning: false,
  audioLevels: { loopback: 0, mic: 0 },
  asrStatus: { loopback: 'idle' as AsrChannelStatus, mic: 'idle' as AsrChannelStatus },
  partialsByChannel: {} as Partial<Record<AudioChannel, WsTranscriptPartialPayload>>,
  utterances: [] as MeetingUtterance[],
  loadingHistory: false,
  renamingSpeakerId: null as string | null,
  privacyConsentAccepted: false,
  privacyModalOpen: false,
  pendingStartOptions: null as SendControlOptions | null,
  replaying: false,
  replayNotice: null as string | null,
  replayError: null as string | null,
  lastError: null as string | null,
};

function buildStartOptions(
  state: MeetingStoreState,
  override?: SendControlOptions | null,
): SendControlOptions {
  const title = (override?.meeting_title ?? state.meetingTitle).trim();
  const options: SendControlOptions = {
    mic_enabled: override?.mic_enabled ?? state.micEnabled,
  };
  if (title) {
    options.meeting_title = title;
  }
  if (override?.kb_ids && override.kb_ids.length > 0) {
    options.kb_ids = override.kb_ids;
  }
  if (override?.source_mode) {
    options.source_mode = override.source_mode;
  }
  return options;
}

export const useMeetingStore = create<MeetingStoreState>((set, get) => ({
  ...INITIAL_STATE,

  reset: () =>
    set({
      ...INITIAL_STATE,
      audioLevels: { loopback: 0, mic: 0 },
      asrStatus: { loopback: 'idle', mic: 'idle' },
      partialsByChannel: {},
      utterances: [],
    }),

  setMeetingTitle: (title) => set({ meetingTitle: title }),

  setMicEnabledLocal: (enabled) => set({ micEnabled: enabled }),

  clearError: () => set({ lastError: null }),

  clearReplayFeedback: () => set({ replayNotice: null, replayError: null }),

  handleStatusEvent: (payload) => {
    set((state) => {
      const incomingMeetingId =
        payload.meeting_id !== undefined ? payload.meeting_id : state.meetingId;
      const switchedMeeting =
        Boolean(incomingMeetingId) &&
        Boolean(state.meetingId) &&
        incomingMeetingId !== state.meetingId;

      const nextUtterances = switchedMeeting
        ? state.utterances.filter((u) => u.meeting_id === incomingMeetingId)
        : state.utterances;

      const nextPartials =
        payload.state === 'idle' || switchedMeeting ? {} : state.partialsByChannel;

      const nextSourceMode =
        payload.source_mode !== undefined
          ? normalizeSourceMode(payload.source_mode)
          : state.sourceMode;

      const nextIsMock =
        typeof payload.is_mock === 'boolean'
          ? payload.is_mock
          : nextSourceMode === 'mock'
            ? true
            : state.isMock;

      const nextTitle =
        typeof payload.meeting_title === 'string' &&
        payload.meeting_title.trim().length > 0 &&
        payload.state !== 'idle'
          ? payload.meeting_title
          : state.meetingTitle;

      return {
        meetingId: incomingMeetingId,
        meetingTitle: nextTitle,
        meetingState: payload.state,
        elapsedMs:
          typeof payload.elapsed_ms === 'number'
            ? Math.max(0, payload.elapsed_ms)
            : state.elapsedMs,
        lastStatusAtMs: Date.now(),
        sourceMode: nextSourceMode,
        isMock: nextIsMock,
        micEnabled:
          typeof payload.mic_enabled === 'boolean'
            ? payload.mic_enabled
            : state.micEnabled,
        silenceWarning:
          typeof payload.silence_warning === 'boolean'
            ? payload.silence_warning
            : payload.state === 'idle'
              ? false
              : state.silenceWarning,
        audioLevels: {
          loopback: clampAudioLevel(payload.audio_levels?.loopback),
          mic: clampAudioLevel(payload.audio_levels?.mic),
        },
        asrStatus: payload.asr_status
          ? {
              loopback: payload.asr_status.loopback ?? state.asrStatus.loopback,
              mic: payload.asr_status.mic ?? state.asrStatus.mic,
            }
          : state.asrStatus,
        partialsByChannel: nextPartials,
        utterances: nextUtterances,
        lastError: payload.error ?? null,
      };
    });
  },

  handleTranscriptPartial: (payload) => {
    set((state) => {
      const switchedMeeting =
        Boolean(payload.meeting_id) &&
        Boolean(state.meetingId) &&
        payload.meeting_id !== state.meetingId;

      const nextPartials: Partial<Record<AudioChannel, WsTranscriptPartialPayload>> =
        switchedMeeting ? {} : { ...state.partialsByChannel };

      if (payload.text.trim().length === 0) {
        delete nextPartials[payload.channel];
      } else {
        nextPartials[payload.channel] = payload;
      }

      return {
        meetingId: payload.meeting_id || state.meetingId,
        utterances: switchedMeeting
          ? state.utterances.filter((u) => u.meeting_id === payload.meeting_id)
          : state.utterances,
        partialsByChannel: nextPartials,
        isMock: payload.is_mock === true ? true : state.isMock,
      };
    });
  },

  handleTranscriptFinal: (payload) => {
    set((state) => {
      const switchedMeeting =
        Boolean(payload.meeting_id) &&
        Boolean(state.meetingId) &&
        payload.meeting_id !== state.meetingId;

      const nextPartials: Partial<Record<AudioChannel, WsTranscriptPartialPayload>> =
        switchedMeeting ? {} : { ...state.partialsByChannel };
      delete nextPartials[payload.channel];

      const baseUtterances = switchedMeeting
        ? state.utterances.filter((u) => u.meeting_id === payload.meeting_id)
        : state.utterances;

      const nextUtterances = sortAndDedupeUtterances([
        ...baseUtterances,
        {
          utterance_id: payload.utterance_id,
          meeting_id: payload.meeting_id,
          speaker_id: payload.speaker_id,
          speaker_name: payload.speaker_name,
          speaker_color: payload.speaker_color,
          channel: payload.channel,
          text: payload.text,
          start_ms: payload.start_ms,
          end_ms: payload.end_ms,
          is_mock: payload.is_mock,
        },
      ]);

      return {
        meetingId: payload.meeting_id || state.meetingId,
        partialsByChannel: nextPartials,
        utterances: nextUtterances,
        isMock: payload.is_mock === true ? true : state.isMock,
      };
    });
  },

  handleWsError: (payload) => {
    set({
      lastError: `[${payload.code}] ${payload.message}`,
    });
  },

  hydrateCurrentMeeting: async (apiClient) => {
    set({ loadingHistory: true });
    try {
      const current = await apiClient.getCurrentMeeting();
      const meeting = current.meeting;
      if (!meeting) {
        set({ loadingHistory: false });
        return;
      }

      const utterances = await apiClient.getMeetingUtterances(meeting.id);
      set((state) => {
        const mappedState: MeetingState =
          meeting.status === 'active'
            ? 'listening'
            : meeting.status === 'paused'
              ? 'paused'
              : 'idle';
        const mergedUtterances = sortAndDedupeUtterances([
          ...state.utterances.filter((u) => u.meeting_id === meeting.id),
          ...utterances,
        ]);
        const normalizedMode = normalizeSourceMode(meeting.source_mode);

        return {
          meetingId: meeting.id,
          meetingTitle: meeting.title || state.meetingTitle,
          meetingState: state.meetingState === 'idle' ? mappedState : state.meetingState,
          sourceMode: normalizedMode ?? state.sourceMode,
          isMock:
            typeof meeting.is_mock === 'boolean'
              ? meeting.is_mock
              : normalizedMode === 'mock'
                ? true
                : state.isMock,
          elapsedMs:
            state.elapsedMs === 0 && typeof meeting.duration_s === 'number'
              ? Math.max(0, Math.round(meeting.duration_s * 1000))
              : state.elapsedMs,
          utterances: mergedUtterances,
          loadingHistory: false,
        };
      });
    } catch (err) {
      set({
        loadingHistory: false,
        lastError: formatError(err),
      });
    }
  },

  loadUtterances: async (apiClient, meetingId) => {
    set({ loadingHistory: true });
    try {
      const items = await apiClient.getMeetingUtterances(meetingId);
      set((state) => {
        const merged = sortAndDedupeUtterances([
          ...state.utterances.filter((u) => u.meeting_id === meetingId),
          ...items,
        ]);
        return {
          meetingId,
          utterances: merged,
          loadingHistory: false,
        };
      });
      return get().utterances;
    } catch (err) {
      set({
        loadingHistory: false,
        lastError: formatError(err),
      });
      throw err;
    }
  },

  renameSpeaker: async (apiClient, speakerId, newName) => {
    const trimmed = newName.trim();
    if (!trimmed) {
      throw new Error('说话人名称不能为空');
    }
    set({ renamingSpeakerId: speakerId, lastError: null });
    try {
      const updated = await apiClient.renameSpeaker(speakerId, trimmed);
      const resolvedName = updated.name?.trim() || trimmed;
      set((state) => {
        const updatedUtterances = state.utterances.map((u) =>
          u.speaker_id === speakerId
            ? {
                ...u,
                speaker_name: resolvedName,
                speaker_color: updated.color ?? u.speaker_color,
              }
            : u,
        );
        const updatedPartials: Partial<Record<AudioChannel, WsTranscriptPartialPayload>> =
          {};
        for (const channel of ['loopback', 'mic'] as const) {
          const entry = state.partialsByChannel[channel];
          if (entry) {
            updatedPartials[channel] =
              entry.speaker_id === speakerId
                ? {
                    ...entry,
                    speaker_name: resolvedName,
                    speaker_color: updated.color ?? entry.speaker_color,
                  }
                : entry;
          }
        }
        return {
          utterances: updatedUtterances,
          partialsByChannel: updatedPartials,
          renamingSpeakerId: null,
        };
      });
      return updated;
    } catch (err) {
      set({
        renamingSpeakerId: null,
        lastError: formatError(err),
      });
      throw err;
    }
  },

  requestStartListening: (sendControl, options) => {
    const state = get();
    if (!state.privacyConsentAccepted) {
      set({
        privacyModalOpen: true,
        pendingStartOptions: options ?? null,
      });
      return false;
    }

    const startPayload = buildStartOptions(state, options);
    set({ lastError: null });
    sendControl('start', startPayload);
    return true;
  },

  confirmPrivacyConsent: (sendControl) => {
    const state = get();
    const startPayload = buildStartOptions(state, state.pendingStartOptions);
    set({
      privacyConsentAccepted: true,
      privacyModalOpen: false,
      pendingStartOptions: null,
      lastError: null,
    });
    sendControl('start', startPayload);
  },

  cancelPrivacyConsent: () => {
    set({
      privacyModalOpen: false,
      pendingStartOptions: null,
    });
  },

  toggleMic: (sendControl) => {
    const state = get();
    const nextEnabled = !state.micEnabled;
    set({ micEnabled: nextEnabled, lastError: null });
    if (sendControl && state.meetingState !== 'idle') {
      sendControl('toggle_mic', { mic_enabled: nextEnabled });
    }
  },

  startReplay: async (apiClient, file, options) => {
    const validation = validateReplayFile(file);
    if (!validation.valid) {
      const err = new ApiClientError(
        validation.message ?? '不支持的文件格式',
        400,
        validation.code ?? 'UNSUPPORTED_AUDIO_FORMAT',
      );
      set({ replayError: formatError(err), replayNotice: null });
      throw err;
    }

    set({ replaying: true, replayError: null, replayNotice: null, lastError: null });
    try {
      const response = await apiClient.startReplayMeeting(file, options);
      const resolvedTitle = options?.meetingTitle?.trim() || file.name;
      set((state) => {
        const switched = state.meetingId !== response.meeting_id;
        return {
          replaying: false,
          meetingId: response.meeting_id,
          meetingTitle: resolvedTitle,
          sourceMode: normalizeSourceMode(response.source_mode) ?? 'replay',
          isMock: response.is_mock,
          elapsedMs: switched ? 0 : state.elapsedMs,
          partialsByChannel: switched ? {} : state.partialsByChannel,
          utterances: switched ? [] : state.utterances,
          replayNotice: `模拟回放已启动（${response.meeting_id}，共 ${response.frame_count} 帧，预计 ${formatDurationMs(response.duration_ms)}）`,
        };
      });
      return response;
    } catch (err) {
      set({
        replaying: false,
        replayError: formatError(err),
      });
      throw err;
    }
  },
}));
