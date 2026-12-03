import { create } from 'zustand';
import { ApiClientError, type LocalCoreApiClient } from '../services/apiClient';
import type {
  CopilotBridgeApi,
  PortableAppSettings,
  RuntimeProfile,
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
  type MeetingSourceMode,
  type MeetingState,
  type NetworkDiagnoseResponse,
  type NetworkSettings,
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

export type MockBannerKind =
  | 'none'
  | 'meeting_mock'
  | 'asr_mock'
  | 'llm_or_embed_mock';

export interface MockBannerClassification {
  kind: MockBannerKind;
  label: string;
  title: string;
}

export function classifyMockStatus(options: {
  settings: AppSettings;
  connectivityResults?: Record<string, ConnectivityTestResponse | undefined>;
  meetingId?: string | null;
  meetingState?: MeetingState;
  meetingSourceMode?: MeetingSourceMode | string | null;
  meetingIsMock?: boolean;
  runtimeProfile?: RuntimeProfile;
}): MockBannerClassification {
  const {
    settings,
    connectivityResults = {},
    meetingId = null,
    meetingState = 'idle',
    meetingSourceMode = null,
    meetingIsMock = false,
    runtimeProfile = 'development',
  } = options;
  const isProd = runtimeProfile === 'production';

  if (
    (Boolean(meetingId) && meetingSourceMode === 'mock') ||
    (meetingState !== 'idle' && meetingSourceMode === 'mock')
  ) {
    return {
      kind: 'meeting_mock',
      label: '演示模式数据',
      title: '当前会议为模拟演示数据（source_mode=mock），非真实声卡采集',
    };
  }

  const primaryLlm = settings.llm.profiles.find(
    (p) => p.id === settings.llm.primary_profile_id,
  );
  const llmMock = !primaryLlm || primaryLlm.provider === 'mock';
  const embedMock = settings.embedding.provider === 'mock';

  if (settings.asr.provider === 'mock') {
    if (isProd) {
      return {
        kind: 'asr_mock',
        label: '语音识别待配置',
        title: '生产环境已禁止 Mock 降级，请点击前往系统设置配置真实语音识别与模型密钥',
      };
    }
    return {
      kind: 'asr_mock',
      label: llmMock && embedMock ? '演示模式' : '演示模式（ASR 模拟）',
      title: '当前语音识别为本地模拟模式，点击前往系统设置切换为真实云端模型',
    };
  }

  const anyMockConnectivity = Object.values(connectivityResults).some(
    (res) => res?.is_mock === true,
  );
  if (llmMock || embedMock || anyMockConnectivity) {
    const scopeLabel =
      llmMock && embedMock ? 'LLM/向量' : llmMock ? '仅 LLM' : '仅向量';
    return {
      kind: 'llm_or_embed_mock',
      label: isProd ? `模型待配置（${scopeLabel}）` : `部分模拟（${scopeLabel}）`,
      title: isProd
        ? `语音识别已选真实服务，但${scopeLabel}仍未配置真实模型，点击前往系统设置补全`
        : `语音识别已选真实服务，但${scopeLabel}仍使用模拟模型，点击前往系统设置切换`,
    };
  }

  if (meetingState !== 'idle' && meetingIsMock && meetingSourceMode !== 'replay') {
    return {
      kind: 'meeting_mock',
      label: '演示模式数据',
      title: '当前会议包含模拟数据，非真实云端链路',
    };
  }

  return {
    kind: 'none',
    label: '',
    title: '',
  };
}

export interface LiveStartReadiness {
  ready: boolean;
  code: string | null;
  reason: string | null;
}

export function evaluateLiveStartReadiness(options: {
  isConnected: boolean;
  runtimeProfile: RuntimeProfile;
  realAudioCapture?: boolean;
  settings: AppSettings;
  audioDevices: AudioDevicesResponse | null;
  serverAudioBackend?: string | null;
  micEnabled: boolean;
}): LiveStartReadiness {
  const {
    isConnected,
    runtimeProfile,
    realAudioCapture,
    settings,
    audioDevices,
    serverAudioBackend,
    micEnabled,
  } = options;

  if (!isConnected) {
    return {
      ready: false,
      code: 'WS_DISCONNECTED',
      reason: '正在连接本地引擎，请稍候…',
    };
  }

  if (runtimeProfile !== 'production') {
    return { ready: true, code: null, reason: null };
  }

  if (realAudioCapture === false) {
    return {
      ready: false,
      code: 'REAL_CAPTURE_DISABLED',
      reason: '当前运行配置未启用真实音频采集（REAL_CAPTURE_DISABLED）',
    };
  }

  if (audioDevices?.is_mock === true || serverAudioBackend === 'mock') {
    return {
      ready: false,
      code: 'AUDIO_DEVICE_UNAVAILABLE',
      reason: '未检测到可用的 Windows WASAPI 真实音频设备，请检查声卡或扬声器连接',
    };
  }

  const outId = (settings.audio.output_device_id || 'default').trim() || 'default';
  if (
    audioDevices &&
    outId !== 'default' &&
    !audioDevices.outputs.some((d) => d.id === outId)
  ) {
    return {
      ready: false,
      code: 'AUDIO_DEVICE_UNAVAILABLE',
      reason: '所选系统输出回采设备不存在或已断开，请在「系统设置 → 音频与采集」重新选择',
    };
  }

  const inId = (settings.audio.input_device_id || 'default').trim() || 'default';
  if (
    micEnabled &&
    audioDevices &&
    inId !== 'default' &&
    !audioDevices.inputs.some((d) => d.id === inId)
  ) {
    return {
      ready: false,
      code: 'AUDIO_DEVICE_UNAVAILABLE',
      reason: '所选麦克风设备不存在或已断开，请重选输入设备或先关闭麦克风',
    };
  }

  const asrProvider = settings.asr.provider.trim().toLowerCase();
  if (!asrProvider || asrProvider === 'mock') {
    return {
      ready: false,
      code: 'PROVIDER_NOT_CONFIGURED',
      reason:
        '尚未配置真实语音识别服务，请先前往「系统设置」配置火山引擎豆包、阿里云百炼或腾讯云 ASR',
    };
  }

  if (!settings.asr.has_credentials) {
    return {
      ready: false,
      code: 'PROVIDER_NOT_CONFIGURED',
      reason: '尚未保存语音识别密钥，请前往「系统设置」填写密钥并加密保存',
    };
  }

  if (
    (asrProvider === 'volcengine' || asrProvider === 'doubao' || asrProvider === 'bytedance') &&
    !(settings.asr.app_id ?? '').trim()
  ) {
    return {
      ready: false,
      code: 'PROVIDER_NOT_CONFIGURED',
      reason: '火山引擎豆包语音识别缺少 APP ID，请在「系统设置」中补全',
    };
  }

  if (asrProvider === 'tencent' && !(settings.asr.app_id ?? '').trim()) {
    return {
      ready: false,
      code: 'PROVIDER_NOT_CONFIGURED',
      reason: '腾讯云实时语音识别缺少 AppID，请在「系统设置」中补全',
    };
  }

  const primaryLlm = settings.llm.profiles.find(
    (p) => p.id === settings.llm.primary_profile_id,
  );
  if (!primaryLlm || primaryLlm.provider.trim().toLowerCase() === 'mock') {
    return {
      ready: false,
      code: 'PROVIDER_NOT_CONFIGURED',
      reason: '尚未配置真实解释大模型，请前往「系统设置」配置通义千问 / DeepSeek / Ollama',
    };
  }

  if (
    primaryLlm.provider.trim().toLowerCase() !== 'ollama' &&
    !primaryLlm.has_api_key
  ) {
    return {
      ready: false,
      code: 'PROVIDER_NOT_CONFIGURED',
      reason: `主用大模型「${primaryLlm.name}」尚未保存 API Key，请前往「系统设置」补全`,
    };
  }

  return { ready: true, code: null, reason: null };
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
    network: { ...DEFAULT_APP_SETTINGS.network },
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
  networkDiagnostics: NetworkDiagnoseResponse | null;
  networkDiagnosticsLoading: boolean;
  networkDiagnosticsError: string | null;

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
  runNetworkDiagnostics: (
    apiClient: LocalCoreApiClient,
    timeoutMs?: number,
  ) => Promise<NetworkDiagnoseResponse>;

  updateAudio: (patch: Partial<AudioSettings>) => void;
  updateAsr: (patch: Partial<AsrSettings>) => void;
  updateEmbedding: (patch: Partial<EmbeddingSettings>) => void;
  updateExplain: (patch: Partial<ExplainSettings>) => void;
  updateNetwork: (patch: Partial<NetworkSettings>) => void;

  addLlmProfileFromPreset: (templateKey: LlmProfilePreset['templateKey']) => LlmProfile;
  updateLlmProfile: (id: string, patch: Partial<Omit<LlmProfile, 'id' | 'has_api_key'>>) => void;
  removeLlmProfile: (id: string) => void;
  setPrimaryLlmProfile: (id: string) => void;
  setFallbackLlmProfile: (id: string | null) => void;
}

function formatError(err: unknown): string {
  if (err instanceof ApiClientError) {
    const network =
      err.details && typeof err.details.network === 'object' && err.details.network !== null
        ? (err.details.network as Record<string, unknown>)
        : null;
    const advice = typeof network?.advice === 'string' ? network.advice.trim() : '';
    return `[${err.code}] ${err.message}${advice ? ` · ${advice}` : ''}`;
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
  networkDiagnostics: null,
  networkDiagnosticsLoading: false,
  networkDiagnosticsError: null,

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
      networkDiagnostics: null,
      networkDiagnosticsLoading: false,
      networkDiagnosticsError: null,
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
      const authoritative = get().hasLoadedSettings
        ? get().settings
        : await apiClient.getSettings();
      const authoritativeAudio = authoritative.audio;

      const mergedPayload: AppSettings = {
        audio: {
          output_device_id: authoritativeAudio.output_device_id || 'default',
          input_device_id: authoritativeAudio.input_device_id || 'default',
          mic_enabled: imported.audio.mic_enabled,
          remote_diarization_enabled:
            authoritativeAudio.remote_diarization_enabled ?? true,
          diarization_match_threshold:
            authoritativeAudio.diarization_match_threshold ?? 0.54,
          asr_max_sentence_silence_ms:
            authoritativeAudio.asr_max_sentence_silence_ms ?? 500,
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
        network: { ...authoritative.network },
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
          network: {
            ...state.settings.network,
            has_proxy_password: Boolean(result.proxy_configured),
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
          network: {
            ...state.settings.network,
            has_proxy_password: Boolean(result.proxy_configured),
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

  runNetworkDiagnostics: async (apiClient, timeoutMs = 5000) => {
    set({
      networkDiagnosticsLoading: true,
      networkDiagnosticsError: null,
      networkDiagnostics: null,
    });
    try {
      const result = await apiClient.diagnoseNetwork({ timeout_ms: timeoutMs });
      set({
        networkDiagnosticsLoading: false,
        networkDiagnostics: result,
        networkDiagnosticsError: null,
      });
      return result;
    } catch (err) {
      set({
        networkDiagnosticsLoading: false,
        networkDiagnosticsError: formatError(err),
      });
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

  updateNetwork: (patch) =>
    set((state) => ({
      dirty: true,
      saveNotice: null,
      settings: {
        ...state.settings,
        network: { ...state.settings.network, ...patch },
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
