import { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Cpu,
  KeyRound,
  Loader2,
  Mic,
  Plus,
  RefreshCw,
  Save,
  Shield,
  Sliders,
  Sparkles,
  Trash2,
  Volume2,
  XCircle,
} from 'lucide-react';
import { MockModeBadge } from '../components/MockModeBadge';
import { ApiClientError } from '../services/apiClient';
import { getCopilotBridge } from '../services/bridgeClient';
import { useConnectionStore } from '../stores/connectionStore';
import { formatDurationMs, useMeetingStore } from '../stores/meetingStore';
import {
  connectivityKey,
  useSettingsStore,
} from '../stores/settingsStore';
import {
  LLM_PROFILE_PRESETS,
  type ConnectivityTestResponse,
  type ExplainVerbosity,
  type UsageSummaryResponse,
} from '../types/contract';

interface ConnectivityBannerProps {
  result?: ConnectivityTestResponse;
  error?: string;
}

function ConnectivityResultBanner({ result, error }: ConnectivityBannerProps) {
  if (error) {
    return (
      <div className="mt-3 flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-900">
        <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
        <div>
          <div className="font-semibold">连通性测试失败</div>
          <div className="mt-0.5">{error}</div>
        </div>
      </div>
    );
  }

  if (!result) {
    return null;
  }

  return (
    <div
      data-testid={`connectivity-result-${result.target}`}
      className={`mt-3 rounded-lg border p-3 text-xs ${
        result.ok
          ? result.is_mock
            ? 'border-amber-300 bg-amber-50 text-amber-950'
            : 'border-emerald-200 bg-emerald-50 text-emerald-950'
          : 'border-rose-200 bg-rose-50 text-rose-900'
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 font-semibold">
          {result.ok ? (
            <CheckCircle2
              className={`h-4 w-4 ${result.is_mock ? 'text-amber-600' : 'text-emerald-600'}`}
            />
          ) : (
            <XCircle className="h-4 w-4 text-rose-600" />
          )}
          <span>
            {result.ok ? '连通成功' : '连通失败'} · provider={result.provider} · {result.latency_ms}ms
          </span>
        </div>
        {result.is_mock ? <MockModeBadge compact /> : null}
      </div>
      <p className="mt-1.5 opacity-90">{result.message}</p>
    </div>
  );
}

function formatEstimatedCost(costCny: number, hasMockUsage: boolean): string {
  if (hasMockUsage && costCny === 0) {
    return '¥0.00（模拟模式）';
  }
  const formatted = costCny === 0 ? '¥0.00' : `¥${costCny.toFixed(4)}`;
  return hasMockUsage ? `${formatted}（含模拟用量）` : formatted;
}

function isValidUsageSummary(value: unknown): value is UsageSummaryResponse {
  if (!value || typeof value !== 'object') {
    return false;
  }
  const obj = value as Partial<UsageSummaryResponse>;
  return Boolean(
    obj.total &&
      typeof obj.total === 'object' &&
      typeof obj.total.asr_duration_s === 'number' &&
      typeof obj.total.llm_input_tokens === 'number',
  );
}

export function SettingsPage() {
  const apiClient = useConnectionStore((s) => s.apiClient);
  const appStatus = useConnectionStore((s) => s.appStatus);
  const bridgeAvailable = useConnectionStore((s) => s.bridgeAvailable);
  const activeMeetingId = useMeetingStore((s) => s.meetingId);

  const {
    settings,
    secretStatus,
    audioDevices,
    loadingAudioDevices,
    audioDevicesError,
    loading,
    saving,
    dirty,
    saveNotice,
    error,
    connectivityResults,
    connectivityErrors,
    testingMap,
    loadSettings,
    loadAudioDevices,
    saveSettings,
    saveSecrets,
    clearSecret,
    runConnectivityTest,
    updateAudio,
    updateAsr,
    updateEmbedding,
    updateExplain,
    addLlmProfileFromPreset,
    updateLlmProfile,
    removeLlmProfile,
    setPrimaryLlmProfile,
    setFallbackLlmProfile,
  } = useSettingsStore();

  // Ephemeral in-memory input drafts for secrets (NEVER persisted to localStorage)
  const [asrSecretId, setAsrSecretId] = useState('');
  const [asrSecretKey, setAsrSecretKey] = useState('');
  const [llmKeyDrafts, setLlmKeyDrafts] = useState<Record<string, string>>({});
  const [embeddingKeyDraft, setEmbeddingKeyDraft] = useState('');

  // Local usage & cost estimation state (AC-5)
  const [usageSummary, setUsageSummary] = useState<UsageSummaryResponse | null>(null);
  const [loadingUsage, setLoadingUsage] = useState(false);
  const [usageError, setUsageError] = useState<string | null>(null);

  const loadUsageSummary = useCallback(async () => {
    if (!apiClient || typeof apiClient.getUsageSummary !== 'function') {
      return;
    }
    setLoadingUsage(true);
    setUsageError(null);
    try {
      const res = await apiClient.getUsageSummary(activeMeetingId ?? undefined);
      if (isValidUsageSummary(res)) {
        setUsageSummary(res);
      }
    } catch (err) {
      if (
        activeMeetingId &&
        err instanceof ApiClientError &&
        (err.status === 404 || err.code === 'MEETING_NOT_FOUND')
      ) {
        try {
          const fallbackRes = await apiClient.getUsageSummary();
          if (isValidUsageSummary(fallbackRes)) {
            setUsageSummary(fallbackRes);
          }
          return;
        } catch (fallbackErr) {
          setUsageError(
            fallbackErr instanceof Error ? fallbackErr.message : String(fallbackErr),
          );
          return;
        }
      }
      setUsageError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoadingUsage(false);
    }
  }, [apiClient, activeMeetingId]);

  useEffect(() => {
    if (apiClient) {
      // loadSettings internally preserves unsaved local edits when dirty === true
      void loadSettings(apiClient, getCopilotBridge()).catch(() => undefined);
      void loadAudioDevices(apiClient).catch(() => undefined);
      void loadUsageSummary();
    }
  }, [apiClient, loadSettings, loadAudioDevices, loadUsageSummary]);

  const handleRefreshAudioDevices = async () => {
    if (!apiClient) return;
    await loadAudioDevices(apiClient).catch(() => undefined);
  };

  const outputDeviceOptions =
    audioDevices && audioDevices.outputs.length > 0
      ? audioDevices.outputs
      : [
          {
            id: 'default',
            name: '跟随系统默认输出设备',
            is_default: true,
            is_loopback: true,
            sample_rate: 48000,
            channels: 2,
          },
        ];

  const inputDeviceOptions =
    audioDevices && audioDevices.inputs.length > 0
      ? audioDevices.inputs
      : [
          {
            id: 'default',
            name: '跟随系统默认麦克风',
            is_default: true,
            is_loopback: false,
            sample_rate: 48000,
            channels: 1,
          },
        ];

  const hasCurrentOutputOption = outputDeviceOptions.some(
    (d) => d.id === settings.audio.output_device_id,
  );
  const hasCurrentInputOption = inputDeviceOptions.some(
    (d) => d.id === settings.audio.input_device_id,
  );

  const bridge = getCopilotBridge();
  const canCallApi = Boolean(apiClient);

  const handleSaveNonSensitive = async () => {
    if (!apiClient) return;
    await saveSettings(apiClient).catch(() => undefined);
  };

  const handleReload = async () => {
    if (!apiClient) return;
    await loadSettings(apiClient, bridge, { force: true }).catch(() => undefined);
  };

  const ensureDraftSavedBeforeAction = async (): Promise<boolean> => {
    if (!apiClient) return false;
    if (!useSettingsStore.getState().dirty) return true;
    try {
      await saveSettings(apiClient);
      return true;
    } catch {
      return false;
    }
  };

  const handleSaveAsrSecret = async () => {
    const isDashScope = settings.asr.provider === 'dashscope';
    const effectiveSecretId = isDashScope ? '__dashscope_api_key__' : asrSecretId.trim();
    const effectiveSecretKey = asrSecretKey.trim();
    if (!bridge || !effectiveSecretId || !effectiveSecretKey) return;
    await saveSecrets(
      bridge,
      {
        asr: {
          secret_id: effectiveSecretId,
          secret_key: effectiveSecretKey,
        },
      },
      apiClient,
    ).catch(() => undefined);
    setAsrSecretId('');
    setAsrSecretKey('');
    if (apiClient && useSettingsStore.getState().dirty) {
      await saveSettings(apiClient).catch(() => undefined);
    }
  };

  const handleClearAsrSecret = async () => {
    if (!bridge) return;
    await clearSecret(bridge, { scope: 'asr' }, apiClient).catch(() => undefined);
  };

  const handleSaveLlmKey = async (profileId: string) => {
    const keyVal = (llmKeyDrafts[profileId] ?? '').trim();
    if (!bridge || !keyVal) return;
    await saveSecrets(
      bridge,
      { llm_keys: { [profileId]: keyVal } },
      apiClient,
    ).catch(() => undefined);
    setLlmKeyDrafts((prev) => ({ ...prev, [profileId]: '' }));
    if (apiClient && useSettingsStore.getState().dirty) {
      await saveSettings(apiClient).catch(() => undefined);
    }
  };

  const handleClearLlmKey = async (profileId: string) => {
    if (!bridge) return;
    await clearSecret(bridge, { scope: 'llm', profileId }, apiClient).catch(() => undefined);
  };

  const handleSaveEmbeddingKey = async () => {
    const keyVal = embeddingKeyDraft.trim();
    if (!bridge || !keyVal) return;
    await saveSecrets(
      bridge,
      { embedding_api_key: keyVal },
      apiClient,
    ).catch(() => undefined);
    setEmbeddingKeyDraft('');
    if (apiClient && useSettingsStore.getState().dirty) {
      await saveSettings(apiClient).catch(() => undefined);
    }
  };

  const handleClearEmbeddingKey = async () => {
    if (!bridge) return;
    await clearSecret(bridge, { scope: 'embedding' }, apiClient).catch(() => undefined);
  };

  const handleTest = async (target: 'asr' | 'llm' | 'embedding', profileId?: string) => {
    if (!apiClient) return;
    const saved = await ensureDraftSavedBeforeAction();
    if (!saved) return;
    await runConnectivityTest(apiClient, {
      target,
      profile_id: profileId,
      timeout_ms: 5000,
    }).catch(() => undefined);
  };

  const encryptionEnabled =
    secretStatus?.encryptionAvailable ?? appStatus?.encryptionAvailable ?? false;

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-6 pb-12">
      {/* Top Action Header */}
      <div className="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white/95 p-5 shadow-sm backdrop-blur">
        <div>
          <h1 className="text-lg font-bold text-slate-900">系统设置与服务连通性</h1>
          <p className="mt-1 text-xs text-slate-500">
            非敏感配置持久化至本机后端；API Key / SecretKey 仅经 Electron{' '}
            <code className="rounded bg-slate-100 px-1 py-0.5">safeStorage</code>（Windows DPAPI）加密保存，绝不落明文。
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium ${
              encryptionEnabled
                ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                : 'border-amber-200 bg-amber-50 text-amber-800'
            }`}
          >
            <Shield className="h-3.5 w-3.5" />
            <span>
              {encryptionEnabled ? 'DPAPI / safeStorage 加密就绪' : '安全存储未就绪（只读）'}
            </span>
          </span>

          <button
            type="button"
            disabled={!canCallApi || loading}
            onClick={() => void handleReload()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>刷新</span>
          </button>

          <button
            type="button"
            disabled={!canCallApi || saving}
            onClick={() => void handleSaveNonSensitive()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {saving ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Save className="h-3.5 w-3.5" />
            )}
            <span>{dirty ? '保存设置 *' : '保存设置'}</span>
          </button>
        </div>
      </div>

      {!bridgeAvailable ? (
        <div className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-900">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
          <div>
            当前未检测到 Electron <code className="font-mono">window.copilotBridge</code>
            。您可以在界面中预览设置项，但加密密钥存储与本地后端通信需在 Electron 桌面应用中运行。
          </div>
        </div>
      ) : null}

      {saveNotice ? (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-900">
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
          <span>{saveNotice}</span>
        </div>
      ) : null}

      {error ? (
        <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-900">
          <XCircle className="h-4 w-4 shrink-0 text-rose-600" />
          <span>{error}</span>
        </div>
      ) : null}

      {/* Section 1: Audio */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <Volume2 className="h-5 w-5 text-indigo-600" />
            <h2 className="text-base font-bold text-slate-900">1. 音频基础设置</h2>
            {audioDevices?.is_mock ? (
              <MockModeBadge compact label="模拟音频设备（非真实 WASAPI）" />
            ) : null}
          </div>

          <button
            type="button"
            data-testid="refresh-audio-devices-btn"
            disabled={!canCallApi || loadingAudioDevices}
            onClick={() => void handleRefreshAudioDevices()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${loadingAudioDevices ? 'animate-spin' : ''}`}
            />
            <span>刷新设备</span>
          </button>
        </div>

        <p className="mt-1 text-xs text-slate-500">
          Loopback 固定对应「他人」、麦克风对应「我」（统一重采样为 16kHz / 16bit / 单声道 PCM，40ms 帧推送，默认不保存原始音频）。
        </p>

        {audioDevices?.is_mock ? (
          <div
            data-testid="mock-audio-devices-notice"
            className="mt-3 flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900"
          >
            <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
            <span>
              当前音频后端为 <code className="font-mono">{audioDevices.backend}</code>（模拟设备列表），未检测到真实 Windows WASAPI 硬件设备；您仍可在会议页使用「模拟会议」导入 .wav / .json 联调。
            </span>
          </div>
        ) : null}

        {audioDevicesError ? (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
            <XCircle className="h-4 w-4 shrink-0 text-rose-600" />
            <span>获取音频设备列表失败：{audioDevicesError}</span>
          </div>
        ) : null}

        <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
          <div>
            <label htmlFor="audio-output-device" className="block text-xs font-semibold text-slate-700">
              系统输出设备（Loopback = 他人）
            </label>
            <select
              id="audio-output-device"
              value={settings.audio.output_device_id}
              onChange={(e) => updateAudio({ output_device_id: e.target.value })}
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
            >
              {!hasCurrentOutputOption && settings.audio.output_device_id ? (
                <option value={settings.audio.output_device_id}>
                  {settings.audio.output_device_id}（当前配置 / 未检测到）
                </option>
              ) : null}
              {outputDeviceOptions.map((device) => (
                <option key={device.id} value={device.id}>
                  {device.name}
                  {device.is_default ? ' [默认]' : ''}
                  {device.sample_rate ? ` (${device.sample_rate}Hz / ${device.channels}ch)` : ''}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="audio-input-device" className="block text-xs font-semibold text-slate-700">
              麦克风输入设备（我）
            </label>
            <select
              id="audio-input-device"
              value={settings.audio.input_device_id}
              onChange={(e) => updateAudio({ input_device_id: e.target.value })}
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
            >
              {!hasCurrentInputOption && settings.audio.input_device_id ? (
                <option value={settings.audio.input_device_id}>
                  {settings.audio.input_device_id}（当前配置 / 未检测到）
                </option>
              ) : null}
              {inputDeviceOptions.map((device) => (
                <option key={device.id} value={device.id}>
                  {device.name}
                  {device.is_default ? ' [默认]' : ''}
                  {device.sample_rate ? ` (${device.sample_rate}Hz / ${device.channels}ch)` : ''}
                </option>
              ))}
            </select>
          </div>
        </div>

        <label className="mt-4 inline-flex cursor-pointer items-center gap-2.5 text-sm text-slate-700">
          <input
            type="checkbox"
            checked={settings.audio.mic_enabled}
            onChange={(e) => updateAudio({ mic_enabled: e.target.checked })}
            className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
          />
          <span>启用麦克风采集通道（可随时单独关闭）</span>
        </label>
      </section>

      {/* Section 2: ASR */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Mic className="h-5 w-5 text-indigo-600" />
            <h2 className="text-base font-bold text-slate-900">2. 语音识别（ASR）配置</h2>
            {settings.asr.provider === 'mock' ? <MockModeBadge compact /> : null}
          </div>
          <button
            type="button"
            disabled={!canCallApi || Boolean(testingMap[connectivityKey('asr')])}
            onClick={() => void handleTest('asr')}
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {testingMap[connectivityKey('asr')] ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Sparkles className="h-3.5 w-3.5" />
            )}
            <span>测试 ASR 连接</span>
          </button>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-3">
          <div>
            <label htmlFor="asr-provider" className="block text-xs font-semibold text-slate-700">
              ASR 服务商
            </label>
            <select
              id="asr-provider"
              value={settings.asr.provider}
              onChange={(e) => {
                const nextProvider = e.target.value;
                const currentEngine = settings.asr.engine.trim();
                if (nextProvider === 'dashscope') {
                  const shouldSwitchEngine =
                    !currentEngine ||
                    currentEngine === '16k_zh' ||
                    currentEngine === 'bigmodel';
                  updateAsr({
                    provider: nextProvider,
                    ...(shouldSwitchEngine ? { engine: 'paraformer-realtime-v2' } : {}),
                  });
                } else if (nextProvider === 'tencent') {
                  const shouldSwitchEngine =
                    !currentEngine ||
                    currentEngine.startsWith('paraformer') ||
                    currentEngine.startsWith('fun-asr');
                  updateAsr({
                    provider: nextProvider,
                    ...(shouldSwitchEngine ? { engine: '16k_zh' } : {}),
                  });
                } else {
                  updateAsr({ provider: nextProvider });
                }
              }}
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
            >
              <option value="mock">Mock ASR（本地模拟演示）</option>
              <option value="dashscope">阿里云百炼实时语音识别（Paraformer）</option>
              <option value="tencent">腾讯云实时语音识别</option>
            </select>
          </div>

          {settings.asr.provider === 'dashscope' ? (
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                阿里云百炼鉴权说明
              </label>
              <div className="mt-1.5 rounded-lg border border-indigo-100 bg-indigo-50/70 px-3 py-2 text-xs text-indigo-800">
                无需 AppID，下方填写阿里云百炼 API Key（sk-...）即可，可与通义千问 LLM / Embedding 共用同一 Key。
              </div>
            </div>
          ) : (
            <div>
              <label htmlFor="asr-app-id" className="block text-xs font-semibold text-slate-700">
                腾讯云 AppID（非敏感，随设置保存）
              </label>
              <input
                id="asr-app-id"
                data-testid="asr-app-id-input"
                type="text"
                value={settings.asr.app_id ?? ''}
                onChange={(e) => updateAsr({ app_id: e.target.value })}
                placeholder="例如：1250000000"
                className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
              />
            </div>
          )}

          <div>
            <label htmlFor="asr-engine" className="block text-xs font-semibold text-slate-700">
              识别引擎模型
            </label>
            <input
              id="asr-engine"
              type="text"
              value={settings.asr.engine}
              onChange={(e) => updateAsr({ engine: e.target.value })}
              placeholder={
                settings.asr.provider === 'dashscope' ? 'paraformer-realtime-v2' : '16k_zh'
              }
              className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
            />
          </div>
        </div>

        <label className="mt-4 inline-flex cursor-pointer items-center gap-2.5 text-sm text-slate-700">
          <input
            type="checkbox"
            checked={settings.asr.hotwords_enabled}
            onChange={(e) => updateAsr({ hotwords_enabled: e.target.checked })}
            className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
          />
          <span>启用业务术语热词增强（M5 启用热词表同步）</span>
        </label>

        {/* Encrypted ASR credentials */}
        <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-slate-800">
              <KeyRound className="h-4 w-4 text-slate-500" />
              <span>
                {settings.asr.provider === 'dashscope'
                  ? '阿里云百炼 DashScope API Key（safeStorage 加密存储）'
                  : 'ASR 密钥凭证（safeStorage 加密存储）'}
              </span>
            </div>
            <span
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                settings.asr.has_credentials
                  ? 'bg-emerald-100 text-emerald-800'
                  : 'bg-slate-200 text-slate-600'
              }`}
            >
              {settings.asr.has_credentials ? '已加密配置' : '未配置密钥'}
            </span>
          </div>

          {settings.asr.provider === 'dashscope' ? (
            <div className="mt-3">
              <input
                type="password"
                autoComplete="off"
                data-testid="asr-dashscope-key-input"
                value={asrSecretKey}
                onChange={(e) => setAsrSecretKey(e.target.value)}
                placeholder="输入阿里云百炼 API Key（sk-...，保存后不回显明文）"
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none"
              />
            </div>
          ) : (
            <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
              <input
                type="password"
                autoComplete="off"
                value={asrSecretId}
                onChange={(e) => setAsrSecretId(e.target.value)}
                placeholder="输入 SecretId（保存后不回显明文）"
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none"
              />
              <input
                type="password"
                autoComplete="off"
                value={asrSecretKey}
                onChange={(e) => setAsrSecretKey(e.target.value)}
                placeholder="输入 SecretKey（保存后不回显明文）"
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none"
              />
            </div>
          )}

          <div className="mt-3 flex flex-wrap gap-2">
            <button
              type="button"
              disabled={
                !bridge ||
                !asrSecretKey.trim() ||
                (settings.asr.provider !== 'dashscope' && !asrSecretId.trim())
              }
              onClick={() => void handleSaveAsrSecret()}
              className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300"
            >
              加密保存并同步
            </button>
            {settings.asr.has_credentials ? (
              <button
                type="button"
                disabled={!bridge}
                onClick={() => void handleClearAsrSecret()}
                className="rounded-md border border-rose-200 bg-white px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-50 disabled:opacity-50"
              >
                清除 ASR 密钥
              </button>
            ) : null}
          </div>
        </div>

        <ConnectivityResultBanner
          result={connectivityResults[connectivityKey('asr')]}
          error={connectivityErrors[connectivityKey('asr')]}
        />
      </section>

      {/* Section 3: Multi-LLM Profiles */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Cpu className="h-5 w-5 text-indigo-600" />
            <h2 className="text-base font-bold text-slate-900">3. 多 LLM 模型档案配置</h2>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {LLM_PROFILE_PRESETS.map((preset) => (
              <button
                key={preset.templateKey}
                type="button"
                onClick={() => addLlmProfileFromPreset(preset.templateKey)}
                className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700"
                title={preset.description}
              >
                <Plus className="h-3 w-3" />
                <span>{preset.label}</span>
              </button>
            ))}
          </div>
        </div>

        {/* Primary & Fallback selector */}
        <div className="mt-4 grid grid-cols-1 gap-4 rounded-lg border border-slate-100 bg-slate-50 p-4 md:grid-cols-2">
          <div>
            <label htmlFor="llm-primary-profile" className="block text-xs font-semibold text-slate-700">
              主用模型档案（Primary）
            </label>
            <select
              id="llm-primary-profile"
              value={settings.llm.primary_profile_id}
              onChange={(e) => setPrimaryLlmProfile(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            >
              {settings.llm.profiles.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.provider})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="llm-fallback-profile" className="block text-xs font-semibold text-slate-700">
              备选切换档案（Fallback，主模型超时时切换）
            </label>
            <select
              id="llm-fallback-profile"
              value={settings.llm.fallback_profile_id ?? ''}
              onChange={(e) =>
                setFallbackLlmProfile(e.target.value ? e.target.value : null)
              }
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            >
              <option value="">不设置备选模型</option>
              {settings.llm.profiles
                .filter((p) => p.id !== settings.llm.primary_profile_id)
                .map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} ({p.provider})
                  </option>
                ))}
            </select>
          </div>
        </div>

        {/* Profile Cards */}
        <div className="mt-4 space-y-4">
          {settings.llm.profiles.map((profile) => {
            const isPrimary = profile.id === settings.llm.primary_profile_id;
            const isFallback = profile.id === settings.llm.fallback_profile_id;
            const testKey = connectivityKey('llm', profile.id);
            const isTesting = Boolean(testingMap[testKey]);

            return (
              <div
                key={profile.id}
                className={`rounded-xl border p-4 ${
                  isPrimary
                    ? 'border-indigo-300 bg-indigo-50/20'
                    : 'border-slate-200 bg-white'
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs text-slate-400">#{profile.id}</span>
                    {isPrimary ? (
                      <span className="rounded-full bg-indigo-600 px-2 py-0.5 text-[11px] font-semibold text-white">
                        主用
                      </span>
                    ) : null}
                    {isFallback ? (
                      <span className="rounded-full bg-slate-700 px-2 py-0.5 text-[11px] font-semibold text-white">
                        备选
                      </span>
                    ) : null}
                    {profile.provider === 'mock' ? <MockModeBadge compact /> : null}
                  </div>

                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={!canCallApi || isTesting}
                      onClick={() => void handleTest('llm', profile.id)}
                      className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {isTesting ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Sparkles className="h-3.5 w-3.5" />
                      )}
                      <span>测试连接</span>
                    </button>

                    <button
                      type="button"
                      disabled={settings.llm.profiles.length <= 1}
                      onClick={() => removeLlmProfile(profile.id)}
                      className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-xs text-slate-500 hover:border-rose-200 hover:bg-rose-50 hover:text-rose-700 disabled:cursor-not-allowed disabled:opacity-40"
                      title="删除该模型档案"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>

                <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-4">
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-600">
                      档案名称
                    </label>
                    <input
                      type="text"
                      value={profile.name}
                      onChange={(e) => updateLlmProfile(profile.id, { name: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
                    />
                  </div>

                  <div>
                    <label className="block text-[11px] font-semibold text-slate-600">
                      Provider 类型
                    </label>
                    <select
                      value={profile.provider}
                      onChange={(e) => updateLlmProfile(profile.id, { provider: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
                    >
                      <option value="mock">mock (本地模拟)</option>
                      <option value="deepseek">deepseek</option>
                      <option value="qwen">qwen (通义千问)</option>
                      <option value="gemini">gemini</option>
                      <option value="ollama">ollama (本机)</option>
                      <option value="openai_compatible">openai_compatible</option>
                    </select>
                  </div>

                  <div>
                    <label className="block text-[11px] font-semibold text-slate-600">
                      Base URL
                    </label>
                    <input
                      type="text"
                      value={profile.base_url}
                      onChange={(e) => updateLlmProfile(profile.id, { base_url: e.target.value })}
                      placeholder="https://api.deepseek.com/v1"
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
                    />
                  </div>

                  <div>
                    <label className="block text-[11px] font-semibold text-slate-600">
                      Model 名称
                    </label>
                    <input
                      type="text"
                      value={profile.model}
                      onChange={(e) => updateLlmProfile(profile.id, { model: e.target.value })}
                      placeholder="deepseek-chat"
                      className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                </div>

                {/* Encrypted API Key row */}
                <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg bg-slate-50 px-3 py-2">
                  <KeyRound className="h-3.5 w-3.5 shrink-0 text-slate-500" />
                  <span
                    className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                      profile.has_api_key
                        ? 'bg-emerald-100 text-emerald-800'
                        : 'bg-slate-200 text-slate-600'
                    }`}
                  >
                    {profile.has_api_key ? 'API Key 已加密存储' : '未设置 API Key'}
                  </span>
                  <input
                    type="password"
                    autoComplete="off"
                    value={llmKeyDrafts[profile.id] ?? ''}
                    onChange={(e) =>
                      setLlmKeyDrafts((prev) => ({ ...prev, [profile.id]: e.target.value }))
                    }
                    placeholder="输入新 API Key（仅加密保存）"
                    className="min-w-[200px] flex-1 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs focus:border-indigo-500 focus:outline-none"
                  />
                  <button
                    type="button"
                    disabled={!bridge || !(llmKeyDrafts[profile.id] ?? '').trim()}
                    onClick={() => void handleSaveLlmKey(profile.id)}
                    className="rounded-md bg-slate-900 px-2.5 py-1 text-xs font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300"
                  >
                    加密保存
                  </button>
                  {profile.has_api_key ? (
                    <button
                      type="button"
                      disabled={!bridge}
                      onClick={() => void handleClearLlmKey(profile.id)}
                      className="rounded-md border border-rose-200 bg-white px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50 disabled:opacity-50"
                    >
                      清除
                    </button>
                  ) : null}
                </div>

                <ConnectivityResultBanner
                  result={connectivityResults[testKey]}
                  error={connectivityErrors[testKey]}
                />
              </div>
            );
          })}
        </div>
      </section>

      {/* Section 4: Embedding */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Sparkles className="h-5 w-5 text-indigo-600" />
            <h2 className="text-base font-bold text-slate-900">4. Embedding 向量模型配置</h2>
            {settings.embedding.provider === 'mock' ? <MockModeBadge compact /> : null}
          </div>
          <button
            type="button"
            disabled={!canCallApi || Boolean(testingMap[connectivityKey('embedding')])}
            onClick={() => void handleTest('embedding')}
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {testingMap[connectivityKey('embedding')] ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Sparkles className="h-3.5 w-3.5" />
            )}
            <span>测试 Embedding 连接</span>
          </button>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-3">
          <div>
            <label htmlFor="embed-provider" className="block text-xs font-semibold text-slate-700">
              Embedding 服务商
            </label>
            <select
              id="embed-provider"
              value={settings.embedding.provider}
              onChange={(e) => updateEmbedding({ provider: e.target.value })}
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            >
              <option value="mock">Mock Embedding（本地模拟）</option>
              <option value="openai_compatible">OpenAI 兼容接口</option>
              <option value="qwen">通义千问 Embedding</option>
              <option value="ollama">Ollama 本地 Embedding</option>
            </select>
          </div>

          <div>
            <label htmlFor="embed-base-url" className="block text-xs font-semibold text-slate-700">
              Base URL
            </label>
            <input
              id="embed-base-url"
              type="text"
              value={settings.embedding.base_url}
              onChange={(e) => updateEmbedding({ base_url: e.target.value })}
              placeholder="https://dashscope.aliyuncs.com/compatible-mode/v1"
              className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="embed-model" className="block text-xs font-semibold text-slate-700">
              模型名称
            </label>
            <input
              id="embed-model"
              type="text"
              value={settings.embedding.model}
              onChange={(e) => updateEmbedding({ model: e.target.value })}
              placeholder="text-embedding-v3"
              className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-2 rounded-lg bg-slate-50 px-3 py-2.5">
          <KeyRound className="h-4 w-4 shrink-0 text-slate-500" />
          <span
            className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
              settings.embedding.has_api_key
                ? 'bg-emerald-100 text-emerald-800'
                : 'bg-slate-200 text-slate-600'
            }`}
          >
            {settings.embedding.has_api_key ? 'Embedding Key 已加密存储' : '未配置 API Key'}
          </span>
          <input
            type="password"
            autoComplete="off"
            value={embeddingKeyDraft}
            onChange={(e) => setEmbeddingKeyDraft(e.target.value)}
            placeholder="输入 Embedding API Key（加密保存不回显）"
            className="min-w-[220px] flex-1 rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
          />
          <button
            type="button"
            disabled={!bridge || !embeddingKeyDraft.trim()}
            onClick={() => void handleSaveEmbeddingKey()}
            className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            加密保存
          </button>
          {settings.embedding.has_api_key ? (
            <button
              type="button"
              disabled={!bridge}
              onClick={() => void handleClearEmbeddingKey()}
              className="rounded-md border border-rose-200 bg-white px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-50 disabled:opacity-50"
            >
              清除
            </button>
          ) : null}
        </div>

        <ConnectivityResultBanner
          result={connectivityResults[connectivityKey('embedding')]}
          error={connectivityErrors[connectivityKey('embedding')]}
        />
      </section>

      {/* Section 5: Explain Segmentation */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex items-center gap-2">
          <Sliders className="h-5 w-5 text-indigo-600" />
          <h2 className="text-base font-bold text-slate-900">5. 解释与语义分段参数</h2>
        </div>
        <p className="mt-1 text-xs text-slate-500">
          依据 SSOT 默认口径：停顿 ≥ 2.0s / 累计 ≥ 150 字 / 最长 45s 触发语义段；「我」通道默认不触发解释。
        </p>

        <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-4">
          <div>
            <label htmlFor="explain-verbosity" className="block text-xs font-semibold text-slate-700">
              解释详略档位
            </label>
            <select
              id="explain-verbosity"
              value={settings.explain.verbosity}
              onChange={(e) =>
                updateExplain({ verbosity: e.target.value as ExplainVerbosity })
              }
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            >
              <option value="concise">简洁（仅核心翻译 + 可提问题）</option>
              <option value="standard">标准（完整四块结构）</option>
              <option value="detailed">详细（含更多业务推演）</option>
            </select>
          </div>

          <div>
            <label htmlFor="explain-pause-seconds" className="block text-xs font-semibold text-slate-700">
              停顿切分阈值（秒）
            </label>
            <input
              id="explain-pause-seconds"
              type="number"
              step="0.1"
              min="0.5"
              max="10"
              value={settings.explain.pause_seconds}
              onChange={(e) =>
                updateExplain({ pause_seconds: Number(e.target.value) || 2.0 })
              }
              className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="explain-max-chars" className="block text-xs font-semibold text-slate-700">
              最大累计字数
            </label>
            <input
              id="explain-max-chars"
              type="number"
              min="30"
              max="1000"
              value={settings.explain.max_chars}
              onChange={(e) =>
                updateExplain({ max_chars: Number(e.target.value) || 150 })
              }
              className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="explain-max-seconds" className="block text-xs font-semibold text-slate-700">
              最长累计时长（秒）
            </label>
            <input
              id="explain-max-seconds"
              type="number"
              min="10"
              max="300"
              value={settings.explain.max_seconds}
              onChange={(e) =>
                updateExplain({ max_seconds: Number(e.target.value) || 45 })
              }
              className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>
        </div>

        <label className="mt-4 inline-flex cursor-pointer items-center gap-2.5 text-sm text-slate-700">
          <input
            type="checkbox"
            checked={settings.explain.explain_self}
            onChange={(e) => updateExplain({ explain_self: e.target.checked })}
            className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
          />
          <span>同时对「我（麦克风）」通道发言触发解释（默认关闭）</span>
        </label>
      </section>

      {/* Section 6: Local Usage & Cost Estimation (AC-5, PRD §9) */}
      <section
        data-testid="usage-summary-section"
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <BarChart3 className="h-5 w-5 text-indigo-600" />
            <h2 className="text-base font-bold text-slate-900">6. 本地用量与费用估算</h2>
            {usageSummary?.total.has_mock_usage || usageSummary?.meeting?.has_mock_usage ? (
              <MockModeBadge compact label="含模拟模式用量（费用 ¥0.00）" />
            ) : null}
          </div>

          <button
            type="button"
            data-testid="refresh-usage-btn"
            disabled={!canCallApi || loadingUsage}
            onClick={() => void loadUsageSummary()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loadingUsage ? 'animate-spin' : ''}`} />
            <span>刷新统计</span>
          </button>
        </div>

        <p className="mt-1 text-xs text-slate-500">
          仅在本机 SQLite 中统计 ASR 时长与 LLM / Embedding 估算 Token 及参考费用，绝不上报任何遥测数据；Mock 模式参考费用固定为 ¥0.00（模拟模式）。
        </p>

        {usageError ? (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
            <XCircle className="h-4 w-4 shrink-0 text-rose-600" />
            <span>获取本地用量统计失败：{usageError}</span>
          </div>
        ) : null}

        <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
          {/* Current Meeting Usage Card */}
          <div
            data-testid="usage-current-meeting-card"
            className="rounded-xl border border-slate-200 bg-slate-50/70 p-4"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-bold text-slate-800">本次会议用量</h3>
              {usageSummary?.meeting ? (
                <span className="font-mono text-[11px] text-slate-500">
                  {usageSummary.meeting.meeting_id}
                </span>
              ) : null}
            </div>

            {usageSummary?.meeting ? (
              <dl className="mt-3 space-y-2 text-xs">
                <div className="flex items-center justify-between">
                  <dt className="text-slate-500">ASR 识别时长</dt>
                  <dd className="font-mono font-semibold text-slate-900">
                    {formatDurationMs(usageSummary.meeting.asr_duration_s * 1000)} (
                    {usageSummary.meeting.asr_duration_s.toFixed(1)}s)
                  </dd>
                </div>
                <div className="flex items-center justify-between">
                  <dt className="text-slate-500">LLM 估算 Token（输入 / 输出）</dt>
                  <dd className="font-mono font-semibold text-slate-900">
                    {usageSummary.meeting.llm_input_tokens.toLocaleString()} /{' '}
                    {usageSummary.meeting.llm_output_tokens.toLocaleString()}
                  </dd>
                </div>
                <div className="flex items-center justify-between">
                  <dt className="text-slate-500">Embedding 估算 Token</dt>
                  <dd className="font-mono font-semibold text-slate-900">
                    {usageSummary.meeting.embedding_tokens.toLocaleString()}
                  </dd>
                </div>
                <div className="flex items-center justify-between border-t border-slate-200 pt-2">
                  <dt className="font-semibold text-slate-700">参考估算费用</dt>
                  <dd
                    data-testid="usage-meeting-cost"
                    className="font-mono text-sm font-bold text-indigo-700"
                  >
                    {formatEstimatedCost(
                      usageSummary.meeting.estimated_cost_cny,
                      usageSummary.meeting.has_mock_usage,
                    )}
                  </dd>
                </div>
              </dl>
            ) : (
              <p className="mt-3 text-xs text-slate-500">
                当前暂无进行中或已关联的会议用量记录。
              </p>
            )}
          </div>

          {/* Total Local Usage Card */}
          <div
            data-testid="usage-total-card"
            className="rounded-xl border border-indigo-100 bg-indigo-50/40 p-4"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-bold text-indigo-950">本机累计用量</h3>
              <span className="rounded-full bg-white px-2 py-0.5 text-[11px] font-semibold text-indigo-700">
                共 {usageSummary?.total.meeting_count ?? 0} 场会议
              </span>
            </div>

            {usageSummary ? (
              <dl className="mt-3 space-y-2 text-xs">
                <div className="flex items-center justify-between">
                  <dt className="text-slate-600">累计 ASR 识别时长</dt>
                  <dd className="font-mono font-semibold text-slate-900">
                    {formatDurationMs(usageSummary.total.asr_duration_s * 1000)} (
                    {usageSummary.total.asr_duration_s.toFixed(1)}s)
                  </dd>
                </div>
                <div className="flex items-center justify-between">
                  <dt className="text-slate-600">累计 LLM Token（输入 / 输出）</dt>
                  <dd className="font-mono font-semibold text-slate-900">
                    {usageSummary.total.llm_input_tokens.toLocaleString()} /{' '}
                    {usageSummary.total.llm_output_tokens.toLocaleString()}
                  </dd>
                </div>
                <div className="flex items-center justify-between">
                  <dt className="text-slate-600">累计 Embedding Token</dt>
                  <dd className="font-mono font-semibold text-slate-900">
                    {usageSummary.total.embedding_tokens.toLocaleString()}
                  </dd>
                </div>
                <div className="flex items-center justify-between border-t border-indigo-200/70 pt-2">
                  <dt className="font-semibold text-indigo-950">累计参考费用</dt>
                  <dd
                    data-testid="usage-total-cost"
                    className="font-mono text-sm font-bold text-indigo-700"
                  >
                    {formatEstimatedCost(
                      usageSummary.total.estimated_cost_cny,
                      usageSummary.total.has_mock_usage,
                    )}
                  </dd>
                </div>
              </dl>
            ) : (
              <p className="mt-3 text-xs text-slate-500">
                {loadingUsage ? '正在加载本机累计用量…' : '暂无本地用量记录。'}
              </p>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
