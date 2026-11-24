import { create } from 'zustand';
import { ApiClientError, type LocalCoreApiClient } from '../services/apiClient';
import type {
  CopilotBridgeApi,
  PortableAppSettings,
  SecretClearTarget,
  SecretStatus,
  SecretSyncResult,
  SecretUpdatePayload,
} from '../types/bridge';
import {
  DEFAULT_APP_SETTINGS,
  LLM_PROFILE_PRESETS,
  type AppSettings,
  type AsrSettings,
  type AudioDevicesResponse,
  type AudioSettings,
  type ConnectivityTestRequest,
  type ConnectivityTestResponse,
  type EmbeddingSettings,
  type ExplainSettings,
  type LlmProfile,
  type LlmProfilePreset,
} from '../types/contract';

export function connectivityKey(target: 'asr' | 'llm' | 'embedding', profileId?: string): string {
  if (target === 'llm' && profileId) {
    return `llm:${profileId}`;
  }
  return target;
}

export function isAnyMockActive(
  settings: AppSettings,
  connectivityResults: Record<string, ConnectivityTestResponse | undefined>,
): boolean {
  const primaryLlm = settings.llm.profiles.find(
    (p) => p.id === settings.llm.primary_profile_id,
  );
  if (
    settings.asr.provider === 'mock' ||
    settings.embedding.provider === 'mock' ||
    primaryLlm?.provider === 'mock'
  ) {
    return true;
  }

  return Object.values(connectivityResults).some((res) => res?.is_mock === true);
}

export function isAllDefaultMock(settings: AppSettings): boolean {
  const primaryLlm = settings.llm.profiles.find(
    (p) => p.id === settings.llm.primary_profile_id,
  );
  return (
    settings.asr.provider === 'mock' &&
    settings.embedding.provider === 'mock' &&
    (!primaryLlm || primaryLlm.provider === 'mock')
  );
}

function cloneDefaultSettings(): AppSettings {
  return {
    audio: { ...DEFAULT_APP_SETTINGS.audio },
    asr: { ...DEFAULT_APP_SETTINGS.asr },
    llm: {
      primary_profile_id: DEFAULT_APP_SETTINGS.llm.primary_profile_id,
      fallback_profile_id: DEFAULT_APP_SETTINGS.llm.fallback_profile_id,
      profiles: DEFAULT_APP_SETTINGS.llm.profiles.map((p) => ({ ...p })),
    },
    embedding: { ...DEFAULT_APP_SETTINGS.embedding },
    explain: { ...DEFAULT_APP_SETTINGS.explain },
  };
}

export interface SettingsStoreState {
  settings: AppSettings;
  secretStatus: SecretStatus | null;
  audioDevices: AudioDevicesResponse | null;
  loadingAudioDevices: boolean;
  audioDevicesError: string | null;
  hasLoadedSettings: boolean;
  loading: boolean;
  saving: boolean;
  dirty: boolean;
  saveNotice: string | null;
  error: string | null;
  connectivityResults: Record<string, ConnectivityTestResponse | undefined>;
  connectivityErrors: Record<string, string | undefined>;
  testingMap: Record<string, boolean>;

  reset: () => void;
  loadSettings: (
    apiClient: LocalCoreApiClient,
    bridge?: CopilotBridgeApi | null,
    options?: { force?: boolean },
  ) => Promise<void>;
  loadAudioDevices: (apiClient: LocalCoreApiClient) => Promise<AudioDevicesResponse>;
  saveSettings: (apiClient: LocalCoreApiClient) => Promise<AppSettings>;
  commitImportedSettings: (
    appliedSettings: AppSettings,
    secretStatus?: SecretStatus | null,
  ) => void;
  applyImportedSettings: (
    apiClient: LocalCoreApiClient,
    imported: PortableAppSettings,
    bridge?: CopilotBridgeApi | null,
  ) => Promise<AppSettings>;
  saveSecrets: (
    bridge: CopilotBridgeApi,
    patch: SecretUpdatePayload,
    apiClient?: LocalCoreApiClient | null,
  ) => Promise<SecretSyncResult>;
  clearSecret: (
    bridge: CopilotBridgeApi,
    target: SecretClearTarget,
    apiClient?: LocalCoreApiClient | null,
  ) => Promise<SecretSyncResult>;
  runConnectivityTest: (
    apiClient: LocalCoreApiClient,
    request: ConnectivityTestRequest,
  ) => Promise<ConnectivityTestResponse>;

  updateAudio: (patch: Partial<AudioSettings>) => void;
  updateAsr: (patch: Partial<AsrSettings>) => void;
  updateEmbedding: (patch: Partial<EmbeddingSettings>) => void;
  updateExplain: (patch: Partial<ExplainSettings>) => void;

  addLlmProfileFromPreset: (templateKey: LlmProfilePreset['templateKey']) => LlmProfile;
  updateLlmProfile: (id: string, patch: Partial<Omit<LlmProfile, 'id' | 'has_api_key'>>) => void;
  removeLlmProfile: (id: string) => void;
  setPrimaryLlmProfile: (id: string) => void;
  setFallbackLlmProfile: (id: string | null) => void;
}

function formatError(err: unknown): string {
  if (err instanceof ApiClientError) {
    return `[${err.code}] ${err.message}`;
  }
  return err instanceof Error ? err.message : String(err);
}

let settingsMutationSeq = 0;

export const useSettingsStore = create<SettingsStoreState>((set, get) => ({
  settings: cloneDefaultSettings(),
  secretStatus: null,
  audioDevices: null,
  loadingAudioDevices: false,
  audioDevicesError: null,
  hasLoadedSettings: false,
  loading: false,
  saving: false,
  dirty: false,
  saveNotice: null,
  error: null,
  connectivityResults: {},
  connectivityErrors: {},
  testingMap: {},

  reset: () => {
    settingsMutationSeq += 1;
    set({
      settings: cloneDefaultSettings(),
      secretStatus: null,
      audioDevices: null,
      loadingAudioDevices: false,
      audioDevicesError: null,
      hasLoadedSettings: false,
      loading: false,
      saving: false,
      dirty: false,
      saveNotice: null,
      error: null,
      connectivityResults: {},
      connectivityErrors: {},
      testingMap: {},
    });
  },

  loadSettings: async (apiClient, bridge, options) => {
    if (!options?.force && get().dirty) {
      if (bridge) {
        const secretStatus = await bridge.getSecretStatus().catch(() => get().secretStatus);
        set({ secretStatus });
      }
      return;
    }

    set({ loading: true, error: null });
    try {
      const [settings, secretStatus] = await Promise.all([
        apiClient.getSettings(),
        bridge ? bridge.getSecretStatus().catch(() => null) : Promise.resolve(null),
      ]);
      set({
        settings,
        secretStatus,
        hasLoadedSettings: true,
        loading: false,
        dirty: false,
        error: null,
      });
    } catch (err) {
      set({
        loading: false,
        error: formatError(err),
      });
      throw err;
    }
  },

  loadAudioDevices: async (apiClient) => {
    set({ loadingAudioDevices: true, audioDevicesError: null });
    try {
      const devices = await apiClient.getAudioDevices();
      set({
        audioDevices: devices,
        loadingAudioDevices: false,
        audioDevicesError: null,
      });
      return devices;
    } catch (err) {
      set({
        loadingAudioDevices: false,
        audioDevicesError: formatError(err),
      });
      throw err;
    }
  },

  saveSettings: async (apiClient) => {
    const sentSettings = get().settings;
    const reqSeq = ++settingsMutationSeq;
    set({ saving: true, error: null, saveNotice: null });
    try {
      const updated = await apiClient.updateSettings(sentSettings);
      if (reqSeq !== settingsMutationSeq) {
        return updated;
      }
      set((state) => {
        if (state.settings === sentSettings) {
          return {
            settings: updated,
            saving: false,
            dirty: false,
            saveNotice: '非敏感设置已保存至本地后端',
          };
        }
        // Newer local edits arrived while PUT was in-flight; preserve them & keep dirty: true
        return {
          saving: false,
          dirty: true,
        };
      });
      return updated;
    } catch (err) {
      if (reqSeq !== settingsMutationSeq) {
        throw err;
      }
      set({
        saving: false,
        error: formatError(err),
      });
      throw err;
    }
  },

  commitImportedSettings: (appliedSettings, secretStatus) => {
    settingsMutationSeq += 1;
    set((state) => ({
      settings: appliedSettings,
      secretStatus: secretStatus !== undefined ? secretStatus : state.secretStatus,
      hasLoadedSettings: true,
      saving: false,
      dirty: false,
      error: null,
      saveNotice: null,
      connectivityResults: {},
      connectivityErrors: {},
    }));
  },

  applyImportedSettings: async (apiClient, imported, bridge) => {
    const reqSeq = ++settingsMutationSeq;
    set({ saving: true, error: null, saveNotice: null });
    try {
      const authoritativeAudio = get().hasLoadedSettings
        ? get().settings.audio
        : (await apiClient.getSettings()).audio;

      const mergedPayload: AppSettings = {
        audio: {
          output_device_id: authoritativeAudio.output_device_id || 'default',
          input_device_id: authoritativeAudio.input_device_id || 'default',
          mic_enabled: imported.audio.mic_enabled,
        },
        asr: {
          provider: imported.asr.provider,
          app_id: imported.asr.app_id,
          engine: imported.asr.engine,
          hotwords_enabled: imported.asr.hotwords_enabled,
          has_credentials: false,
        },
        llm: {
          primary_profile_id: imported.llm.primary_profile_id,
          fallback_profile_id: imported.llm.fallback_profile_id,
          profiles: imported.llm.profiles.map((p) => ({
            ...p,
            has_api_key: false,
          })),
        },
        embedding: {
          provider: imported.embedding.provider,
          base_url: imported.embedding.base_url,
          model: imported.embedding.model,
          has_api_key: false,
        },
        explain: { ...imported.explain },
      };

      const [updated, secretStatus] = await Promise.all([
        apiClient.updateSettings(mergedPayload),
        bridge
          ? bridge.getSecretStatus().catch(() => get().secretStatus)
          : Promise.resolve(get().secretStatus),
      ]);
      if (reqSeq !== settingsMutationSeq) {
        return updated;
      }
      set({
        settings: updated,
        secretStatus,
        hasLoadedSettings: true,
        saving: false,
        dirty: false,
        connectivityResults: {},
        connectivityErrors: {},
      });
      return updated;
    } catch (err) {
      if (reqSeq === settingsMutationSeq) {
        set({
          saving: false,
          error: formatError(err),
        });
      }
      throw err;
    }
  },

  saveSecrets: async (bridge, patch, apiClient) => {
    set({ error: null, saveNotice: null });
    try {
      const result = await bridge.saveSecrets(patch);
      const secretStatus = await bridge.getSecretStatus().catch(() => get().secretStatus);
      const hasUnsavedSettings = get().dirty;

      set((state) => ({
        secretStatus,
        settings: {
          ...state.settings,
          asr: {
            ...state.settings.asr,
            has_credentials: result.asr_configured,
          },
          embedding: {
            ...state.settings.embedding,
            has_api_key: result.embedding_configured,
          },
          llm: {
            ...state.settings.llm,
            profiles: state.settings.llm.profiles.map((p) => ({
              ...p,
              has_api_key: secretStatus
                ? secretStatus.llmKeyProfileIds.includes(p.id)
                : Boolean(patch.llm_keys?.[p.id]) || p.has_api_key,
            })),
          },
        },
        saveNotice: result.synced
          ? hasUnsavedSettings
            ? '密钥已通过系统安全存储加密保存并同步至本地服务内存（您仍有未保存的非敏感设置，请记得点击“保存设置”）'
            : '密钥已通过系统安全存储加密保存并同步至本地服务内存'
          : `密钥已加密保存，但运行时同步未完成：${result.syncError ?? '未知原因'}`,
      }));

      // Only pull full settings from backend when there are no unsaved local edits
      if (apiClient && result.synced && !get().dirty) {
        try {
          const refreshed = await apiClient.getSettings();
          if (!get().dirty) {
            set({ settings: refreshed });
          }
        } catch {
          // Keep optimistic secret flags if settings refresh fails
        }
      }

      return result;
    } catch (err) {
      set({ error: formatError(err) });
      throw err;
    }
  },

  clearSecret: async (bridge, target, apiClient) => {
    set({ error: null, saveNotice: null });
    try {
      const result = await bridge.clearSecret(target);
      const secretStatus = await bridge.getSecretStatus().catch(() => get().secretStatus);
      const hasUnsavedSettings = get().dirty;

      set((state) => ({
        secretStatus,
        settings: {
          ...state.settings,
          asr: {
            ...state.settings.asr,
            has_credentials: result.asr_configured,
          },
          embedding: {
            ...state.settings.embedding,
            has_api_key: result.embedding_configured,
          },
          llm: {
            ...state.settings.llm,
            profiles: state.settings.llm.profiles.map((p) => ({
              ...p,
              has_api_key: secretStatus
                ? secretStatus.llmKeyProfileIds.includes(p.id)
                : target.scope === 'llm' && target.profileId === p.id
                  ? false
                  : p.has_api_key,
            })),
          },
        },
        saveNotice: hasUnsavedSettings
          ? '已清除对应加密密钥并同步状态（您仍有未保存的非敏感设置，请记得点击“保存设置”）'
          : '已清除对应加密密钥并同步状态',
      }));

      // Only pull full settings from backend when there are no unsaved local edits
      if (apiClient && result.synced && !get().dirty) {
        try {
          const refreshed = await apiClient.getSettings();
          if (!get().dirty) {
            set({ settings: refreshed });
          }
        } catch {
          // ignore
        }
      }

      return result;
    } catch (err) {
      set({ error: formatError(err) });
      throw err;
    }
  },

  runConnectivityTest: async (apiClient, request) => {
    const key = connectivityKey(request.target, request.profile_id);
    set((state) => ({
      testingMap: { ...state.testingMap, [key]: true },
      connectivityErrors: { ...state.connectivityErrors, [key]: undefined },
    }));

    try {
      const res = await apiClient.testConnectivity(request);
      set((state) => ({
        testingMap: { ...state.testingMap, [key]: false },
        connectivityResults: { ...state.connectivityResults, [key]: res },
      }));
      return res;
    } catch (err) {
      const message = formatError(err);
      set((state) => ({
        testingMap: { ...state.testingMap, [key]: false },
        connectivityErrors: { ...state.connectivityErrors, [key]: message },
      }));
      throw err;
    }
  },

  updateAudio: (patch) =>
    set((state) => ({
      dirty: true,
      saveNotice: null,
      settings: {
        ...state.settings,
        audio: { ...state.settings.audio, ...patch },
      },
    })),

  updateAsr: (patch) =>
    set((state) => ({
      dirty: true,
      saveNotice: null,
      settings: {
        ...state.settings,
        asr: { ...state.settings.asr, ...patch },
      },
    })),

  updateEmbedding: (patch) =>
    set((state) => ({
      dirty: true,
      saveNotice: null,
      settings: {
        ...state.settings,
        embedding: { ...state.settings.embedding, ...patch },
      },
    })),

  updateExplain: (patch) =>
    set((state) => ({
      dirty: true,
      saveNotice: null,
      settings: {
        ...state.settings,
        explain: { ...state.settings.explain, ...patch },
      },
    })),

  addLlmProfileFromPreset: (templateKey) => {
    const preset =
      LLM_PROFILE_PRESETS.find((item) => item.templateKey === templateKey) ??
      LLM_PROFILE_PRESETS[0];
    const existingIds = new Set(get().settings.llm.profiles.map((p) => p.id));

    let suffix = 1;
    let candidateId = `${preset.templateKey}-${suffix}`;
    while (existingIds.has(candidateId)) {
      suffix += 1;
      candidateId = `${preset.templateKey}-${suffix}`;
    }

    const newProfile: LlmProfile = {
      id: candidateId,
      name: suffix === 1 ? preset.name : `${preset.name} #${suffix}`,
      provider: preset.provider,
      base_url: preset.base_url,
      model: preset.model,
      has_api_key: false,
    };

    set((state) => ({
      dirty: true,
      saveNotice: null,
      settings: {
        ...state.settings,
        llm: {
          ...state.settings.llm,
          profiles: [...state.settings.llm.profiles, newProfile],
        },
      },
    }));

    return newProfile;
  },

  updateLlmProfile: (id, patch) =>
    set((state) => ({
      dirty: true,
      saveNotice: null,
      settings: {
        ...state.settings,
        llm: {
          ...state.settings.llm,
          profiles: state.settings.llm.profiles.map((profile) =>
            profile.id === id ? { ...profile, ...patch } : profile,
          ),
        },
      },
    })),

  removeLlmProfile: (id) =>
    set((state) => {
      const profiles = state.settings.llm.profiles;
      if (profiles.length <= 1) {
        return state;
      }
      const nextProfiles = profiles.filter((p) => p.id !== id);
      const nextPrimary =
        state.settings.llm.primary_profile_id === id
          ? nextProfiles[0].id
          : state.settings.llm.primary_profile_id;
      const nextFallback =
        state.settings.llm.fallback_profile_id === id ||
        state.settings.llm.fallback_profile_id === nextPrimary
          ? null
          : state.settings.llm.fallback_profile_id;

      return {
        dirty: true,
        saveNotice: null,
        settings: {
          ...state.settings,
          llm: {
            primary_profile_id: nextPrimary,
            fallback_profile_id: nextFallback,
            profiles: nextProfiles,
          },
        },
      };
    }),

  setPrimaryLlmProfile: (id) =>
    set((state) => {
      const exists = state.settings.llm.profiles.some((p) => p.id === id);
      if (!exists) {
        return state;
      }
      const nextFallback =
        state.settings.llm.fallback_profile_id === id
          ? null
          : state.settings.llm.fallback_profile_id;
      return {
        dirty: true,
        saveNotice: null,
        settings: {
          ...state.settings,
          llm: {
            ...state.settings.llm,
            primary_profile_id: id,
            fallback_profile_id: nextFallback,
          },
        },
      };
    }),

  setFallbackLlmProfile: (id) =>
    set((state) => {
      if (id !== null) {
        const exists = state.settings.llm.profiles.some((p) => p.id === id);
        if (!exists || id === state.settings.llm.primary_profile_id) {
          return state;
        }
      }
      return {
        dirty: true,
        saveNotice: null,
        settings: {
          ...state.settings,
          llm: {
            ...state.settings.llm,
            fallback_profile_id: id,
          },
        },
      };
    }),
}));
