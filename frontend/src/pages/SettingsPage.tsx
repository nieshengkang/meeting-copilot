import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  AudioLines,
  ChevronRight,
  FileInput,
  FileOutput,
  Info,
  Laptop,
  Layers,
  Workflow,
  Zap,
  CheckCircle2,
  Cpu,
  Eye,
  EyeOff,
  FlaskConical,
  Globe2,
  KeyRound,
  Loader2,
  Lock,
  Mic,
  Palette,
  PlugZap,
  Plus,
  ShieldCheck,
  Sliders,
  Sparkles,
  Trash2,
  Volume2,
  XCircle,
} from 'lucide-react';
import { toast } from 'sonner';
import { SettingsNoticeStrip, SettingsPageHeader, SettingsTabs } from '../components/settings/SettingsSectionLayout';
import '../components/settings/settings.css';
import { MockModeBadge } from '../components/MockModeBadge';
import { AppearanceSettingsPanel } from '../components/settings/AppearanceSettingsPanel';
import { AudioSettingsPanel } from '../components/settings/AudioSettingsPanel';
import {
  DiagnosticsSettingsPanel,
  type DiagnosticsUpdateStateSnapshot,
} from '../components/settings/DiagnosticsSettingsPanel';
import { ExplainSettingsPanel } from '../components/settings/ExplainSettingsPanel';
import { McpSettingsPanel } from '../components/settings/McpSettingsPanel';
import { NetworkSettingsPanel } from '../components/settings/NetworkSettingsPanel';
import {
  ExportSettingsModal,
  ImportSettingsModal,
  stripElectronIpcPrefix,
  toPortableAppSettings,
  type PendingImportState,
} from '../components/settings/SettingsTransferModals';
import {
  Badge,
  Button,
  Input,
  Switch,
  cn,
} from '../components/ui';
import { ApiClientError } from '../services/apiClient';
import { getCopilotBridge } from '../services/bridgeClient';
import {
  resolveActiveRuntimeProfile,
  useConnectionStore,
} from '../stores/connectionStore';
import {
  connectivityKey,
  isAnyMockActive,
  useSettingsStore,
} from '../stores/settingsStore';
import { useThemeStore } from '../stores/themeStore';
import { isFigmaDemoRoute } from '../utils/figmaDemoSeed';
import {
  LLM_PROFILE_PRESETS,
  type AppSettings,
  type ConnectivityTestResponse,
  type SpeakerInfo,
} from '../types/contract';

export type SettingsCategoryId =
  | 'providers'
  | 'network'
  | 'audio'
  | 'explain'
  | 'appearance'
  | 'diagnostics'
  | 'mcp';

const SETTINGS_CATEGORIES: ReadonlyArray<{
  id: SettingsCategoryId;
  label: string;
  description: string;
  shortDesc: string;
  icon: typeof Cpu;
}> = [
    {
      id: 'providers',
      label: '模型与服务商',
      description: '一站式配置语音识别、实时解释与知识库向量化服务',
      shortDesc: '语音识别、实时解释与向量化',
      icon: Cpu,
    },
    {
      id: 'network',
      label: '网络',
      description: '配置联网方式与代理，仅本机生效',
      shortDesc: '自动回退、系统代理与自定义代理',
      icon: Globe2,
    },
    {
      id: 'audio',
      label: '音频与采集',
      description: '选择会议声音输入输出设备与声纹识别',
      shortDesc: '输入输出设备与多人声纹识别',
      icon: Volume2,
    },
    {
      id: 'explain',
      label: '解释与分段',
      description: '控制解释触发方式、详略档位与分段节奏',
      shortDesc: '自动解释开关、详略档位与分段',
      icon: Sliders,
    },
    {
      id: 'appearance',
      label: '外观与快捷键',
      description: '调整明暗外观、侧栏布局与常用快捷键',
      shortDesc: '主题外观、侧栏布局与快捷键',
      icon: Palette,
    },
    {
      id: 'diagnostics',
      label: '系统诊断与安全',
      description: '查看引擎运行状态、日志诊断与本机密钥',
      shortDesc: '运行状态、诊断导出与密钥安全',
      icon: ShieldCheck,
    },
    {
      id: 'mcp',
      label: 'MCP / 智能体接入',
      description: '查看本地只读 MCP Server 配置片段、工具列表并执行连接自检',
      shortDesc: 'stdio 只读接入与连接自检',
      icon: PlugZap,
    },
  ];

const DASHSCOPE_COMPAT_BASE_URL =
  'https://dashscope.aliyuncs.com/compatible-mode/v1';

const VOLCENGINE_ASR_MODELS = [
  {
    value: 'seedasr_twopass',
    label: '豆包大模型 2.0 · 双向流式二遍精修（推荐）',
  },
  {
    value: 'seedasr_streaming',
    label: '豆包大模型 2.0 · 纯流式极速模式',
  },
  {
    value: 'bigmodel_twopass',
    label: '豆包流式大模型 1.0 · 二遍精修（兼容 1.0 资源包）',
  },
] as const;

const DASHSCOPE_ASR_MODELS = [
  { value: 'paraformer-realtime-v2', label: 'Paraformer v2（兼容默认）' },
  { value: 'fun-asr-realtime', label: 'FunASR Realtime（端到端抗噪）' },
  { value: 'qwen3-asr-flash-realtime', label: 'Qwen3-ASR-Flash（千问实时大模型）' },
] as const;

const DASHSCOPE_LLM_MODELS = [
  { value: 'qwen-plus', label: '通义千问 Plus（均衡推荐）' },
  { value: 'qwen-max', label: '通义千问 Max（高精准）' },
  { value: 'qwen-turbo', label: '通义千问 Turbo（极速低延迟）' },
] as const;

const DASHSCOPE_EMBED_MODELS = [
  { value: 'text-embedding-v4', label: 'text-embedding-v4（推荐）' },
  { value: 'text-embedding-v3', label: 'text-embedding-v3' },
] as const;

const AUTO_SAVE_DEBOUNCE_MS = 900;

/**
 * Wave 18 扩展的桌面桥接方法（`frontend/src/types/bridge.ts` 不在本 Issue 的 Allowed Modules 内，
 * 这里用局部类型扩展声明；electron 侧真实类型见 `frontend/electron/types.ts`）。
 */
interface OpenLogsDirectoryResult {
  opened: boolean;
  path: string;
  error?: string;
}

type UpdateStateSnapshot = DiagnosticsUpdateStateSnapshot;

type DiagnosticsBridgeApi = NonNullable<ReturnType<typeof getCopilotBridge>> & {
  openLogsDirectory?: () => Promise<OpenLogsDirectoryResult>;
  getUpdateState?: () => Promise<UpdateStateSnapshot>;
  checkForUpdates?: () => Promise<UpdateStateSnapshot>;
  installUpdateNow?: () => Promise<boolean>;
  deferUpdateInstall?: () => Promise<boolean>;
  onUpdateStateChange?: (callback: (state: UpdateStateSnapshot) => void) => () => void;
};

/** 以浏览器下载方式落盘 blob（Electron 会弹出保存对话框） */
function triggerBlobDownload(blob: Blob, filename: string): void {
  if (
    typeof document === 'undefined' ||
    typeof URL === 'undefined' ||
    typeof URL.createObjectURL !== 'function'
  ) {
    return;
  }
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  setTimeout(() => {
    if (typeof URL.revokeObjectURL === 'function') {
      URL.revokeObjectURL(url);
    }
  }, 500);
}

/** 诊断包导出失败时的可读提示（401 / 404 / 网络 / 其它） */
function formatDiagnosticsExportError(err: unknown): string {
  if (err instanceof ApiClientError) {
    if (err.status === 401 || err.code === 'UNAUTHORIZED') {
      return '导出诊断包失败：本地引擎鉴权未通过（Token 无效或已过期），请重启客户端后重试';
    }
    if (err.status === 404) {
      return '导出诊断包失败：当前本地引擎版本尚未提供诊断包导出接口';
    }
    if (err.code === 'NETWORK_ERROR' || err.status === 0) {
      return '导出诊断包失败：未能连接本地引擎，请确认引擎已启动';
    }
    return `导出诊断包失败：${err.message}`;
  }
  return `导出诊断包失败：${err instanceof Error ? err.message : String(err)}`;
}

interface ConnectivityBannerProps {
  result?: ConnectivityTestResponse;
  error?: string;
}

function ConnectivityResultBanner({ result, error }: ConnectivityBannerProps) {
  if (error) {
    return (
      <div className="mt-3 flex items-start gap-2 rounded-lg border border-status-danger/25 bg-status-danger/10 p-3 text-xs text-rose-700 dark:text-rose-300">
        <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-status-danger" />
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
      className={cn(
        'mt-3 rounded-lg border p-3 text-xs',
        result.ok
          ? result.is_mock
            ? 'border-status-warning/35 bg-status-warning/10 text-amber-900 dark:text-amber-200'
            : 'border-status-success/30 bg-status-success/10 text-emerald-800 dark:text-emerald-200'
          : 'border-status-danger/30 bg-status-danger/10 text-rose-800 dark:text-rose-200',
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 font-semibold">
          {result.ok ? (
            <CheckCircle2
              className={cn(
                'h-4 w-4',
                result.is_mock ? 'text-status-warning' : 'text-status-success',
              )}
            />
          ) : (
            <XCircle className="h-4 w-4 text-status-danger" />
          )}
          <span className="tabular-nums-strict">
            {result.ok ? '连通成功' : '连通失败'} · {result.provider} · {result.latency_ms}ms
          </span>
        </div>
        {result.is_mock ? <MockModeBadge compact /> : null}
      </div>
      <p className="mt-1.5 opacity-90">{result.message}</p>
    </div>
  );
}

interface HubServiceStatusPillProps {
  simulated?: boolean;
  testId: string;
  label: string;
  testing: boolean;
  configured: boolean;
  result?: ConnectivityTestResponse;
  error?: string;
}

function HubServiceStatusPill({
  simulated,
  testId,
  label,
  testing,
  configured,
  result,
  error,
}: HubServiceStatusPillProps) {
  if (simulated) return <Badge variant="warning" size="sm" data-testid={testId}>模拟数据</Badge>;
  if (testing) {
    return (
      <Badge variant="brand" size="sm" shape="pill" data-testid={testId}>
        <Loader2 className="h-3 w-3 animate-spin" />
        <span>{label}连接中…</span>
      </Badge>
    );
  }
  if (error) {
    return (
      <Badge variant="danger" size="sm" shape="pill" data-testid={testId} title={error}>
        <XCircle className="h-3 w-3" />
        <span>{label}连接失败</span>
      </Badge>
    );
  }
  if (result) {
    return (
      <Badge
        variant={result.ok ? (result.is_mock ? 'warning' : 'success') : 'danger'}
        size="sm"
        shape="pill"
        data-testid={testId}
        title={result.message}
        className="tabular-nums-strict"
      >
        {result.ok ? (
          <CheckCircle2 className="h-3 w-3" />
        ) : (
          <XCircle className="h-3 w-3" />
        )}
        <span>
          {result.ok ? `已连通 ${result.latency_ms}ms` : '连接异常'}
        </span>
      </Badge>
    );
  }
  return (
    <Badge
      variant={configured ? 'brand' : 'default'}
      size="sm"
      shape="pill"
      data-testid={testId}
    >
      <span>
        {configured ? '已配置' : '待配置'}
      </span>
    </Badge>
  );
}

type ProviderSection = 'asr' | 'llm' | 'embedding';

interface ProviderKeyProps {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  configured: boolean;
}

function ProviderKey({ id, label, value, onChange, configured }: ProviderKeyProps) {
  const [visible, setVisible] = useState(false);
  return <div className="min-w-0 flex-1">
    <label htmlFor={id} className="text-[13px] font-medium text-ink-secondary">{label}</label>
    <div className="mt-1.5 flex h-[38px] items-center gap-2 rounded-lg border border-border-soft bg-surface pl-3 pr-1.5 focus-within:border-brand">
      <KeyRound size={15} className="shrink-0 text-ink-muted" />
      <input id={id} type={visible ? 'text' : 'password'} autoComplete="off" data-testid={`${id}-input`} value={value}
        className="min-w-0 flex-1 bg-transparent text-sm placeholder:text-ink-muted focus:outline-none"
        placeholder={configured ? '已加密保存，输入新值以替换' : `粘贴${label}`} onChange={e => onChange(e.target.value)} />
      <Button size="icon-sm" variant="ghost" aria-label={`${visible ? '隐藏' : '显示'}${label}`} onClick={() => setVisible(!visible)}>
        {visible ? <EyeOff size={16} /> : <Eye size={16} />}
      </Button>
    </div>
  </div>;
}

export function SettingsPage({ initialSection }: {
  initialSection?: 'appearance' | 'scope' | 'diagnostics' | 'audio';
  onOpenCommandPalette?: () => void;
} = {}) {
  const apiClient = useConnectionStore((s) => s.apiClient);
  const connection = useConnectionStore((s) => s.connection);
  const appStatus = useConnectionStore((s) => s.appStatus);
  const serverStatus = useConnectionStore((s) => s.serverStatus);
  const wsState = useConnectionStore((s) => s.wsState);
  const bridgeAvailable = useConnectionStore((s) => s.bridgeAvailable);
  const restartBackend = useConnectionStore((s) => s.restartBackend);
  const runtimeProfile = resolveActiveRuntimeProfile(
    serverStatus,
    appStatus,
    connection,
  );
  const isProduction = runtimeProfile === 'production';

  const theme = useThemeStore((s) => s.theme);

  const setTheme = useThemeStore((s) => s.setTheme);
  const sidebarCollapsed = useThemeStore((s) => s.sidebarCollapsed);
  const setSidebarCollapsed = useThemeStore((s) => s.setSidebarCollapsed);

  const {
    settings,
    secretStatus,
    audioDevices,
    loadingAudioDevices,
    audioDevicesError,
    hasLoadedSettings,
    loading,
    saving,
    dirty,
    error,
    connectivityResults,
    connectivityErrors,
    testingMap,
    loadSettings,
    loadAudioDevices,
    saveSettings,
    commitImportedSettings,
    applyImportedSettings,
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

  const [activeCategory, setActiveCategory] =
    useState<SettingsCategoryId>(initialSection === 'scope' ? 'diagnostics' : initialSection ?? 'providers');
  const [scopeOpen, setScopeOpen] = useState(initialSection === 'scope');
  const [providerSection, setProviderSection] = useState<ProviderSection>('asr');
  useEffect(() => {
    if (initialSection) {
      setActiveCategory(initialSection === 'scope' ? 'diagnostics' : initialSection);
      setScopeOpen(initialSection === 'scope');
    }
  }, [initialSection]);
  const [advancedMode, setAdvancedMode] = useState(false);
  const [voiceprintSpeakers, setVoiceprintSpeakers] = useState<SpeakerInfo[]>([]);
  const [voiceprintLoading, setVoiceprintLoading] = useState(false);
  const [voiceprintError, setVoiceprintError] = useState<string | null>(null);

  // Volcengine Seed-ASR & DashScope Provider Hub local draft state (ephemeral, NEVER written to localStorage)
  const [hubVolcKey, setHubVolcKey] = useState('');
  const [hubVolcEngine, setHubVolcEngine] = useState<string>(() =>
    settings.asr.provider === 'volcengine' &&
      VOLCENGINE_ASR_MODELS.some((m) => m.value === settings.asr.engine)
      ? settings.asr.engine
      : 'seedasr_twopass',
  );
  const [hubVolcApplying, setHubVolcApplying] = useState(false);
  const [hubDashscopeKey, setHubDashscopeKey] = useState('');
  const [hubAsrModel, setHubAsrModel] = useState<string>(() =>
    settings.asr.provider === 'dashscope' &&
      DASHSCOPE_ASR_MODELS.some((m) => m.value === settings.asr.engine)
      ? settings.asr.engine
      : 'paraformer-realtime-v2',
  );
  const [hubLlmModel, setHubLlmModel] = useState<string>(() => {
    const qwen = settings.llm.profiles.find((p) => p.provider === 'qwen');
    return qwen?.model || 'qwen-plus';
  });
  const [hubEmbedModel, setHubEmbedModel] = useState<string>(() =>
    settings.embedding.provider === 'qwen' && settings.embedding.model
      ? settings.embedding.model
      : 'text-embedding-v4',
  );
  const [hubApplying, setHubApplying] = useState(false);

  // Advanced mode ephemeral secret drafts (NEVER written to localStorage)
  const [asrSecretId, setAsrSecretId] = useState('');
  const [asrSecretKey, setAsrSecretKey] = useState('');
  const [llmKeyDrafts, setLlmKeyDrafts] = useState<Record<string, string>>({});
  const [embeddingKeyDraft, setEmbeddingKeyDraft] = useState('');

  // Diagnostics actions
  const [restartingEngine, setRestartingEngine] = useState(false);
  const [confirmClearAll, setConfirmClearAll] = useState(false);
  const [clearingAllSecrets, setClearingAllSecrets] = useState(false);

  // Wave 18 / M18-FE-001：运行日志目录与诊断包导出
  const [openingLogsDir, setOpeningLogsDir] = useState(false);
  const [exportingDiagnostics, setExportingDiagnostics] = useState(false);
  const [diagnosticsExportStatus, setDiagnosticsExportStatus] = useState<{
    kind: 'success' | 'error';
    message: string;
  } | null>(null);

  // Wave 18 / M18-FE-003：自动更新状态（主进程推送 + 手动检查）
  const [updateState, setUpdateState] = useState<UpdateStateSnapshot | null>(null);
  const [checkingUpdate, setCheckingUpdate] = useState(false);

  // Portable settings export / import modal state
  const [exportModalOpen, setExportModalOpen] = useState(false);
  const [exportingSettings, setExportingSettings] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const [pickingImportFile, setPickingImportFile] = useState(false);
  const [pendingImport, setPendingImport] = useState<PendingImportState | null>(null);
  const [importingSettings, setImportingSettings] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);

  const autoSaveTimerRef = useRef<number | null>(null);
  const suppressAutoSaveRef = useRef(false);
  const lastAutoSavedSettingsRef = useRef<AppSettings | null>(null);
  const latestApiClientRef = useRef(apiClient);
  latestApiClientRef.current = apiClient;

  const bridge = getCopilotBridge() as DiagnosticsBridgeApi | null;
  const canCallApi = Boolean(apiClient);
  const mockActive = isAnyMockActive(settings, connectivityResults);

  const loadVoiceprintSpeakers = useCallback(async () => {
    if (!apiClient || typeof apiClient.listSpeakers !== 'function') {
      setVoiceprintSpeakers([]);
      return;
    }
    setVoiceprintLoading(true);
    setVoiceprintError(null);
    try {
      const items = await apiClient.listSpeakers({ scope: 'persistent' });
      setVoiceprintSpeakers(items.filter((item) => item.has_voiceprint));
    } catch (err) {
      setVoiceprintError(err instanceof Error ? err.message : String(err));
    } finally {
      setVoiceprintLoading(false);
    }
  }, [apiClient]);

  useEffect(() => {
    if (activeCategory === 'audio') {
      void loadVoiceprintSpeakers();
    }
  }, [activeCategory, loadVoiceprintSpeakers]);

  // Wave 18 / M18-FE-003：订阅主进程更新状态（未配置更新源时为 disabled，不产生任何请求）
  useEffect(() => {
    if (!bridge?.getUpdateState) {
      return;
    }
    let cancelled = false;
    void bridge
      .getUpdateState()
      .then((state) => {
        if (!cancelled) {
          setUpdateState(state);
        }
      })
      .catch(() => undefined);
    const unsubscribe = bridge.onUpdateStateChange?.((state) => {
      if (!cancelled) {
        setUpdateState(state);
      }
    });
    return () => {
      cancelled = true;
      unsubscribe?.();
    };
  }, [bridge]);

  const cancelPendingAutoSave = useCallback(() => {
    if (autoSaveTimerRef.current !== null) {
      window.clearTimeout(autoSaveTimerRef.current);
      autoSaveTimerRef.current = null;
    }
  }, []);

  useEffect(() => {
    if (apiClient) {
      void loadSettings(apiClient, getCopilotBridge()).catch(() => undefined);
      void loadAudioDevices(apiClient).catch(() => undefined);
    }
  }, [apiClient, loadSettings, loadAudioDevices]);

  // Keep Hub model selectors synced when settings reload from backend
  useEffect(() => {
    if (settings.asr.provider === 'dashscope' && settings.asr.engine) {
      setHubAsrModel(
        DASHSCOPE_ASR_MODELS.some((m) => m.value === settings.asr.engine)
          ? settings.asr.engine
          : 'paraformer-realtime-v2',
      );
    }
    const qwen =
      settings.llm.profiles.find(
        (p) => p.id === settings.llm.primary_profile_id && p.provider === 'qwen',
      ) ?? settings.llm.profiles.find((p) => p.provider === 'qwen');
    if (qwen?.model) {
      setHubLlmModel(qwen.model);
    }
    if (settings.embedding.provider === 'qwen' && settings.embedding.model) {
      setHubEmbedModel(settings.embedding.model);
    }
  }, [
    settings.asr.provider,
    settings.asr.engine,
    settings.llm.primary_profile_id,
    settings.llm.profiles,
    settings.embedding.provider,
    settings.embedding.model,
  ]);

  // Flush any pending debounced non-sensitive edit on unmount (declared BEFORE debounce effect
  // so unmount cleanup sees the active timer before cancelPendingAutoSave clears it)
  useEffect(() => {
    return () => {
      const hadPendingTimer = autoSaveTimerRef.current !== null;
      if (autoSaveTimerRef.current !== null) {
        window.clearTimeout(autoSaveTimerRef.current);
        autoSaveTimerRef.current = null;
      }
      const latestClient = latestApiClientRef.current;
      const storeState = useSettingsStore.getState();
      if (
        hadPendingTimer &&
        latestClient &&
        storeState.dirty &&
        !storeState.saving &&
        !suppressAutoSaveRef.current &&
        storeState.settings !== lastAutoSavedSettingsRef.current
      ) {
        lastAutoSavedSettingsRef.current = storeState.settings;
        void storeState.saveSettings(latestClient).catch(() => undefined);
      }
    };
  }, []);

  // Debounced auto-save for non-sensitive settings edits (guarded against infinite failure retry loop)
  useEffect(() => {
    cancelPendingAutoSave();
    if (
      !dirty ||
      !apiClient ||
      saving ||
      loading ||
      hubApplying ||
      suppressAutoSaveRef.current ||
      settings === lastAutoSavedSettingsRef.current
    ) {
      return;
    }
    autoSaveTimerRef.current = window.setTimeout(() => {
      autoSaveTimerRef.current = null;
      const currentState = useSettingsStore.getState();
      if (
        !currentState.dirty ||
        currentState.saving ||
        suppressAutoSaveRef.current ||
        currentState.settings === lastAutoSavedSettingsRef.current
      ) {
        return;
      }
      lastAutoSavedSettingsRef.current = currentState.settings;
      void saveSettings(apiClient)
        .then(() => {
          toast.success('设置已自动保存');
        })
        .catch(() => undefined);
    }, AUTO_SAVE_DEBOUNCE_MS);

    return () => cancelPendingAutoSave();
  }, [
    dirty,
    apiClient,
    saving,
    loading,
    hubApplying,
    settings,
    saveSettings,
    cancelPendingAutoSave,
  ]);

  const handleRefreshAudioDevices = async () => {
    if (!apiClient) return;
    await loadAudioDevices(apiClient).catch(() => undefined);
  };

  const handleSaveNonSensitive = async () => {
    if (!apiClient) return;
    cancelPendingAutoSave();
    lastAutoSavedSettingsRef.current = null;
    try {
      await saveSettings(apiClient);
      toast.success('设置已保存');
    } catch {
      // Error surfaced in store
    }
  };

  const ensureDraftSavedBeforeAction = async (): Promise<boolean> => {
    if (!apiClient) return false;
    cancelPendingAutoSave();
    if (!useSettingsStore.getState().dirty) return true;
    lastAutoSavedSettingsRef.current = null;
    try {
      await saveSettings(apiClient);
      return true;
    } catch {
      return false;
    }
  };

  // AC-5: Alibaba DashScope Single-Key Provider Hub — save all 3 secrets + settings + parallel 3-way test
  const handleApplyDashScopeHub = async () => {
    if (!apiClient) {
      toast.error('本地引擎尚未就绪，请稍后再试');
      return;
    }

    const currentSettings = useSettingsStore.getState().settings;
    const existingQwenProfile =
      currentSettings.llm.profiles.find(
        (p) =>
          p.id === currentSettings.llm.primary_profile_id &&
          p.provider === 'qwen',
      ) ?? currentSettings.llm.profiles.find((p) => p.provider === 'qwen');

    const trimmedKey = hubDashscopeKey.trim();
    const hasExistingDashscopeSecrets =
      (currentSettings.asr.provider === 'dashscope' &&
        currentSettings.asr.has_credentials) ||
      Boolean(existingQwenProfile?.has_api_key) ||
      (currentSettings.embedding.provider === 'qwen' &&
        currentSettings.embedding.has_api_key);

    if (!trimmedKey && !hasExistingDashscopeSecrets) {
      toast.warning('请先粘贴阿里云百炼 API Key（sk-...）');
      return;
    }

    cancelPendingAutoSave();
    lastAutoSavedSettingsRef.current = null;
    suppressAutoSaveRef.current = true;
    setHubApplying(true);

    try {
      const qwenProfile = existingQwenProfile ?? addLlmProfileFromPreset('qwen');
      const qwenProfileId = qwenProfile.id;

      updateLlmProfile(qwenProfileId, {
        name: existingQwenProfile ? existingQwenProfile.name : '通义千问',
        provider: 'qwen',
        base_url: DASHSCOPE_COMPAT_BASE_URL,
        model: hubLlmModel,
      });
      setPrimaryLlmProfile(qwenProfileId);
      updateAsr({
        provider: 'dashscope',
        engine: hubAsrModel,
      });
      updateEmbedding({
        provider: 'qwen',
        base_url: DASHSCOPE_COMPAT_BASE_URL,
        model: hubEmbedModel,
      });

      if (trimmedKey) {
        if (!bridge) {
          toast.warning('当前为浏览器预览环境，无法保存加密密钥，仅更新非敏感模型配置');
        } else {
          const syncRes = await saveSecrets(
            bridge,
            {
              asr: {
                secret_id: '__dashscope_api_key__',
                secret_key: trimmedKey,
              },
              llm_keys: {
                [qwenProfileId]: trimmedKey,
              },
              embedding_api_key: trimmedKey,
            },
            null,
          );
          if (syncRes.synced) {
            setHubDashscopeKey('');
          } else {
            toast.warning(
              `密钥已加密保存，但运行时同步未完成：${syncRes.syncError ?? '未知原因'}`,
            );
          }
        }
      }

      await saveSettings(apiClient);

      const results = await Promise.allSettled([
        runConnectivityTest(apiClient, { target: 'asr', timeout_ms: 5000 }),
        runConnectivityTest(apiClient, {
          target: 'llm',
          profile_id: qwenProfileId,
          timeout_ms: 5000,
        }),
        runConnectivityTest(apiClient, { target: 'embedding', timeout_ms: 5000 }),
      ]);

      const okCount = results.filter(
        (r) => r.status === 'fulfilled' && r.value.ok,
      ).length;
      if (okCount === 3) {
        toast.success('阿里云百炼三路服务已保存并全部连通');
      } else if (okCount > 0) {
        toast.warning(`已保存配置：${okCount}/3 路服务连通成功，请检查其余项`);
      } else {
        toast.error('配置已保存，但连通性测试未通过，请核对 API Key');
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '保存阿里云百炼配置失败');
    } finally {
      setHubApplying(false);
      suppressAutoSaveRef.current = false;
    }
  };

  const handleApplyVolcengineHub = async () => {
    if (!apiClient) {
      toast.error('本地引擎尚未就绪，请等待底部状态栏就绪后重试');
      return;
    }
    const trimmedKey = hubVolcKey.trim();
    const alreadyConfigured =
      settings.asr.provider === 'volcengine' && settings.asr.has_credentials;
    if (!trimmedKey && !alreadyConfigured) {
      toast.warning('请先粘贴火山豆包语音 API Key（或访问令牌），再测试连通性');
      return;
    }
    cancelPendingAutoSave();
    suppressAutoSaveRef.current = true;
    setHubVolcApplying(true);
    try {
      updateAsr({
        provider: 'volcengine',
        engine: hubVolcEngine,
      });
      if (trimmedKey) {
        if (!bridge) {
          toast.warning('当前为浏览器预览环境，无法保存加密密钥，仅更新非敏感配置');
        } else {
          const syncRes = await saveSecrets(
            bridge,
            {
              asr: {
                secret_id: (settings.asr.app_id ?? '').trim() || '__volcengine_access_token__',
                secret_key: trimmedKey,
              },
            },
            null,
          );
          if (syncRes.synced) {
            setHubVolcKey('');
          } else {
            toast.warning(
              `密钥已加密保存，但运行时同步未完成：${syncRes.syncError ?? '未知原因'}`,
            );
          }
        }
      }
      await saveSettings(apiClient);
      const res = await runConnectivityTest(apiClient, {
        target: 'asr',
        timeout_ms: 5000,
      });
      if (res.ok) {
        toast.success(`火山豆包实时语音识别已连通（${res.latency_ms}ms）`);
      } else {
        toast.error(res.message || '火山豆包语音连通性测试未通过');
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '测试火山豆包语音失败');
    } finally {
      setHubVolcApplying(false);
      suppressAutoSaveRef.current = false;
    }
  };

  // Quick Provider Presets
  const handleApplyVolcengineAsrPreset = async () => {
    cancelPendingAutoSave();
    updateAsr({
      provider: 'volcengine',
      engine: 'seedasr_twopass',
      hotwords_enabled: true,
    });
    setProviderSection('asr');
    setAdvancedMode(true);
    if (apiClient) {
      await saveSettings(apiClient).catch(() => undefined);
    }
    toast.info('已切换为「火山引擎豆包大模型流式 ASR（二遍精修）」，请填写 API Key，使用旧版令牌时再填 APP ID');
  };

  const handleApplyTencentDeepSeekPreset = async () => {
    cancelPendingAutoSave();
    let deepseek = useSettingsStore
      .getState()
      .settings.llm.profiles.find((p) => p.provider === 'deepseek');
    if (!deepseek) {
      deepseek = addLlmProfileFromPreset('deepseek');
    }
    setPrimaryLlmProfile(deepseek.id);
    updateAsr({ provider: 'tencent', engine: '16k_zh' });
    setProviderSection('asr');
    setAdvancedMode(true);
    if (apiClient) {
      await saveSettings(apiClient).catch(() => undefined);
    }
    toast.info('已切换为「腾讯云 ASR + DeepSeek」组合，请在下方填写对应密钥');
  };

  const handleApplyOllamaPreset = async () => {
    cancelPendingAutoSave();
    let ollama = useSettingsStore
      .getState()
      .settings.llm.profiles.find((p) => p.provider === 'ollama');
    if (!ollama) {
      ollama = addLlmProfileFromPreset('ollama');
    }
    setPrimaryLlmProfile(ollama.id);
    updateEmbedding({
      provider: 'ollama',
      base_url: 'http://127.0.0.1:11434/v1',
      model: 'nomic-embed-text',
    });
    if (apiClient) {
      await saveSettings(apiClient).catch(() => undefined);
    }
    toast.success('已切换为 Ollama 本地离线模型配置（无需云端密钥）');
  };

  const handleApplyMockPreset = async () => {
    if (isProduction) {
      toast.error('生产运行模式下已禁用演示模式，请配置真实服务商');
      return;
    }
    cancelPendingAutoSave();
    let mockProfile = useSettingsStore
      .getState()
      .settings.llm.profiles.find((p) => p.provider === 'mock');
    if (!mockProfile) {
      mockProfile = addLlmProfileFromPreset('mock');
    }
    setPrimaryLlmProfile(mockProfile.id);
    updateAsr({ provider: 'mock', engine: '16k_zh' });
    updateEmbedding({ provider: 'mock', base_url: '', model: 'mock-embed' });
    if (apiClient) {
      await saveSettings(apiClient).catch(() => undefined);
    }
    toast.info('已切换至演示模式（模拟数据，无需任何云端密钥）');
  };

  // Advanced Mode secret handlers
  const handleSaveAsrSecret = async () => {
    const isDashScope = settings.asr.provider === 'dashscope';
    const isVolcengine = settings.asr.provider === 'volcengine';
    const effectiveSecretId = isDashScope
      ? '__dashscope_api_key__'
      : isVolcengine
        ? (settings.asr.app_id ?? '').trim() || '__volcengine_access_token__'
        : asrSecretId.trim();
    const effectiveSecretKey = asrSecretKey.trim();
    if (!bridge || !effectiveSecretId || !effectiveSecretKey) return;
    cancelPendingAutoSave();
    try {
      const syncRes = await saveSecrets(
        bridge,
        {
          asr: {
            secret_id: effectiveSecretId,
            secret_key: effectiveSecretKey,
          },
        },
        apiClient,
      );
      if (syncRes.synced) {
        setAsrSecretId('');
        setAsrSecretKey('');
        toast.success('语音识别密钥已加密保存');
      } else {
        toast.warning(
          `语音识别密钥已保存，但同步未完成：${syncRes.syncError ?? '未知原因'}`,
        );
      }
      if (apiClient && useSettingsStore.getState().dirty) {
        await saveSettings(apiClient).catch(() => undefined);
      }
    } catch {
      toast.error('保存语音识别密钥失败，请重试');
    }
  };

  const handleClearAsrSecret = async () => {
    if (!bridge) return;
    try {
      await clearSecret(bridge, { scope: 'asr' }, apiClient);
      toast.info('已清除语音识别密钥');
    } catch {
      toast.error('清除语音识别密钥失败');
    }
  };

  const handleSaveLlmKey = async (profileId: string) => {
    const keyVal = (llmKeyDrafts[profileId] ?? '').trim();
    if (!bridge || !keyVal) return;
    cancelPendingAutoSave();
    try {
      const syncRes = await saveSecrets(
        bridge,
        { llm_keys: { [profileId]: keyVal } },
        apiClient,
      );
      if (syncRes.synced) {
        setLlmKeyDrafts((prev) => ({ ...prev, [profileId]: '' }));
        toast.success('模型 API Key 已加密保存');
      } else {
        toast.warning(
          `模型 API Key 已保存，但同步未完成：${syncRes.syncError ?? '未知原因'}`,
        );
      }
      if (apiClient && useSettingsStore.getState().dirty) {
        await saveSettings(apiClient).catch(() => undefined);
      }
    } catch {
      toast.error('保存模型 API Key 失败，请重试');
    }
  };

  const handleClearLlmKey = async (profileId: string) => {
    if (!bridge) return;
    try {
      await clearSecret(bridge, { scope: 'llm', profileId }, apiClient);
      toast.info('已清除该模型 API Key');
    } catch {
      toast.error('清除模型 API Key 失败');
    }
  };

  const handleSaveEmbeddingKey = async () => {
    const keyVal = embeddingKeyDraft.trim();
    if (!bridge || !keyVal) return;
    cancelPendingAutoSave();
    try {
      const syncRes = await saveSecrets(
        bridge,
        { embedding_api_key: keyVal },
        apiClient,
      );
      if (syncRes.synced) {
        setEmbeddingKeyDraft('');
        toast.success('向量模型 API Key 已加密保存');
      } else {
        toast.warning(
          `向量模型 API Key 已保存，但同步未完成：${syncRes.syncError ?? '未知原因'}`,
        );
      }
      if (apiClient && useSettingsStore.getState().dirty) {
        await saveSettings(apiClient).catch(() => undefined);
      }
    } catch {
      toast.error('保存向量模型 API Key 失败，请重试');
    }
  };

  const handleClearEmbeddingKey = async () => {
    if (!bridge) return;
    try {
      await clearSecret(bridge, { scope: 'embedding' }, apiClient);
      toast.info('已清除向量模型 API Key');
    } catch {
      toast.error('清除向量模型 API Key 失败');
    }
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

  const handleRestartEngine = async () => {
    setRestartingEngine(true);
    try {
      await restartBackend();
      toast.success('本地引擎已重启');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '重启本地引擎失败');
    } finally {
      setRestartingEngine(false);
    }
  };

  const handleClearAllSecrets = async () => {
    if (!bridge) return;
    setClearingAllSecrets(true);
    try {
      await clearSecret(bridge, { scope: 'asr' }, apiClient);
      await clearSecret(bridge, { scope: 'embedding' }, apiClient);
      const profileIds = new Set<string>([
        ...(secretStatus?.llmKeyProfileIds ?? []),
        ...settings.llm.profiles.filter((p) => p.has_api_key).map((p) => p.id),
      ]);
      for (const pid of profileIds) {
        await clearSecret(bridge, { scope: 'llm', profileId: pid }, apiClient);
      }
      setConfirmClearAll(false);
      toast.success('已清除本机全部已保存的加密密钥');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '清除密钥失败');
    } finally {
      setClearingAllSecrets(false);
    }
  };

  // Wave 18 / M18-FE-001：打开真实日志目录（MC_DATA_DIR/logs）
  const handleOpenLogsDirectory = async () => {
    if (!bridge?.openLogsDirectory) {
      toast.error('打开日志目录仅在桌面客户端中可用');
      return;
    }
    setOpeningLogsDir(true);
    try {
      const result = await bridge.openLogsDirectory();
      if (result?.opened) {
        toast.success('已在文件管理器中打开日志目录');
      } else {
        toast.error(`打开日志目录失败：${result?.error ?? '未知原因'}`);
      }
    } catch (err) {
      toast.error(`打开日志目录失败：${stripElectronIpcPrefix(err)}`);
    } finally {
      setOpeningLogsDir(false);
    }
  };

  // Wave 18 / M18-FE-001：一键导出脱敏诊断包（GET /api/v1/diagnostics/export，blob 下载）
  const handleExportDiagnostics = async () => {
    if (!apiClient || typeof apiClient.exportDiagnosticsBundle !== 'function') {
      setDiagnosticsExportStatus({
        kind: 'error',
        message: '导出诊断包失败：本地引擎尚未就绪，请等待底部状态栏就绪后重试',
      });
      return;
    }
    setExportingDiagnostics(true);
    setDiagnosticsExportStatus(null);
    try {
      const file = await apiClient.exportDiagnosticsBundle();
      triggerBlobDownload(file.blob, file.filename);
      let clientVersion = '';
      if (typeof bridge?.getAppVersion === 'function') {
        clientVersion = await bridge.getAppVersion().catch(() => '');
      }
      const versionLabel = clientVersion.trim()
        ? `v${clientVersion.trim().replace(/^v/i, '')}`
        : '版本未知';
      const message = `诊断包已开始下载：${file.filename}（客户端 ${versionLabel}），请在保存对话框中确认保存位置。`;
      setDiagnosticsExportStatus({ kind: 'success', message });
      toast.success(`诊断包已开始下载：${file.filename}`);
    } catch (err) {
      const message = formatDiagnosticsExportError(err);
      setDiagnosticsExportStatus({ kind: 'error', message });
      toast.error(message);
    } finally {
      setExportingDiagnostics(false);
    }
  };

  // Wave 18 / M18-FE-003：手动检查更新 / 安装确认
  const handleCheckForUpdates = async () => {
    if (!bridge?.checkForUpdates) {
      toast.error('检查更新仅在桌面客户端中可用');
      return;
    }
    setCheckingUpdate(true);
    try {
      const next = await bridge.checkForUpdates();
      setUpdateState(next);
    } catch (err) {
      toast.error(`检查更新失败：${stripElectronIpcPrefix(err)}`);
    } finally {
      setCheckingUpdate(false);
    }
  };

  const handleInstallUpdateNow = async () => {
    if (!bridge?.installUpdateNow) {
      return;
    }
    const ok = await bridge.installUpdateNow().catch(() => false);
    if (!ok) {
      toast.warning('当前未执行安装：会议进行中或更新尚未下载完成');
    }
  };

  const handleDeferUpdateInstall = async () => {
    if (!bridge?.deferUpdateInstall) {
      return;
    }
    const ok = await bridge.deferUpdateInstall().catch(() => false);
    if (ok) {
      toast.success('已设置：下次退出并重启后安装更新');
    }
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

  const encryptionEnabled =
    secretStatus?.encryptionAvailable ?? appStatus?.encryptionAvailable ?? false;

  const savedSecretCount = secretStatus
    ? (secretStatus.asrConfigured ? 1 : 0) +
    (Array.isArray(secretStatus.llmKeyProfileIds)
      ? secretStatus.llmKeyProfileIds.length
      : 0) +
    (secretStatus.embeddingConfigured ? 1 : 0)
    : (settings.asr.has_credentials ? 1 : 0) +
    settings.llm.profiles.filter((p) => p.has_api_key).length +
    (settings.embedding.has_api_key ? 1 : 0);

  const canTransferSettings = Boolean(
    bridge?.exportSettingsBundle &&
    bridge?.pickSettingsImportBundle &&
    bridge?.applySettingsImportBundle,
  );

  const handleConfirmExportSettings = async (options: {
    includeSecrets: boolean;
    passphrase: string;
  }) => {
    if (!bridge?.exportSettingsBundle) {
      toast.error('配置导出仅在桌面客户端中可用');
      return;
    }
    setExportingSettings(true);
    setExportError(null);
    try {
      const result = await bridge.exportSettingsBundle({
        settings: toPortableAppSettings(useSettingsStore.getState().settings),
        uiPreferences: {
          theme: useThemeStore.getState().theme,
          sidebar_collapsed: useThemeStore.getState().sidebarCollapsed,
        },
        includeSecrets: options.includeSecrets,
        passphrase: options.passphrase,
      });
      if (result.canceled) {
        return;
      }
      setExportModalOpen(false);
      toast.success(
        result.includedSecrets
          ? `已导出加密配置（含 ${result.secretCount} 项 API 密钥），可在新电脑一键导入`
          : '已导出脱敏系统设置（不含 API 密钥）',
      );
    } catch (err) {
      setExportError(stripElectronIpcPrefix(err));
    } finally {
      setExportingSettings(false);
    }
  };

  const handleStartImportSettings = async () => {
    if (!bridge?.pickSettingsImportBundle) {
      toast.error('配置导入仅在桌面客户端中可用');
      return;
    }
    // Cancel any pending debounced auto-save before entering import flow
    cancelPendingAutoSave();
    setPickingImportFile(true);
    setImportError(null);
    try {
      const picked = await bridge.pickSettingsImportBundle();
      if (picked.canceled || !picked.importToken || !picked.preview) {
        return;
      }
      setPendingImport({
        importToken: picked.importToken,
        fileName: picked.fileName ?? '配置文件',
        preview: picked.preview,
      });
    } catch (err) {
      toast.error(stripElectronIpcPrefix(err));
    } finally {
      setPickingImportFile(false);
    }
  };

  const handleConfirmImportSettings = async (passphrase: string) => {
    if (!pendingImport || !bridge?.applySettingsImportBundle) {
      return;
    }
    if (!apiClient) {
      setImportError('本地引擎尚未就绪，请等待底部状态栏就绪后重试');
      return;
    }
    // Suppress and cancel any debounced auto-save BEFORE IPC apply so it cannot race import
    cancelPendingAutoSave();
    suppressAutoSaveRef.current = true;
    setImportingSettings(true);
    setImportError(null);
    let applied;
    try {
      applied = await bridge.applySettingsImportBundle({
        importToken: pendingImport.importToken,
        passphrase,
      });
    } catch (err) {
      // Passphrase error, rollback on backend failure, or token check — keep modal open for immediate retry
      suppressAutoSaveRef.current = false;
      setImportError(stripElectronIpcPrefix(err));
      setImportingSettings(false);
      return;
    }

    try {
      let updated: AppSettings;
      if (applied.appliedSettings) {
        commitImportedSettings(applied.appliedSettings, applied.secretStatus);
        updated = applied.appliedSettings;
      } else {
        updated = await applyImportedSettings(apiClient, applied.settings, bridge);
      }
      lastAutoSavedSettingsRef.current = updated;

      // Apply UI preferences & clear ephemeral secret draft inputs
      setTheme(applied.uiPreferences.theme);
      setSidebarCollapsed(applied.uiPreferences.sidebar_collapsed);
      setHubDashscopeKey('');
      setAsrSecretId('');
      setAsrSecretKey('');
      setLlmKeyDrafts({});
      setEmbeddingKeyDraft('');
      setPendingImport(null);

      if (applied.secretsImported) {
        if (applied.secretSyncResult?.synced === false) {
          toast.warning(
            `已导入配置与 ${applied.secretCount} 项密钥，但后端同步提示：${applied.secretSyncResult.syncError ?? '请稍后重试'}`,
          );
        } else {
          toast.success(
            `已导入系统设置并同步 ${applied.secretCount} 项加密密钥（已保留本机音频与网络配置）`,
          );
        }
      } else {
        toast.success('已导入系统设置（已保留本机音频/网络配置与现有密钥）');
      }
    } catch (err) {
      setPendingImport(null);
      const detail = stripElectronIpcPrefix(err);
      toast.error(`应用导入配置失败：${detail}`);
    } finally {
      suppressAutoSaveRef.current = false;
      setImportingSettings(false);
    }
  };

  const qwenProfile =
    settings.llm.profiles.find(
      (p) => p.id === settings.llm.primary_profile_id && p.provider === 'qwen',
    ) ?? settings.llm.profiles.find((p) => p.provider === 'qwen');
  const primary = settings.llm.profiles.find((p) => p.id === settings.llm.primary_profile_id);
  const transferDisabled = !canTransferSettings || !canCallApi || !hasLoadedSettings || loading ||
    saving || exportingSettings || pickingImportFile || importingSettings;
  const openAdvanced = (section: ProviderSection) => {
    setProviderSection(section);
    setAdvancedMode(true);
  };
  const selectClass = 'mt-1.5 h-[38px] w-full min-w-0 rounded-lg border border-border-soft bg-surface px-3 text-sm text-ink-primary transition-colors focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20';
  const needsVolcKey = settings.asr.provider !== 'volcengine' || !settings.asr.has_credentials;
  const asrNames: Record<string, string> = { volcengine: '火山引擎 · 豆包', dashscope: '阿里云百炼', tencent: '腾讯云' };
  const serviceList = [
    { id: 'asr', icon: AudioLines, color: 'bg-brand-soft text-brand', title: '实时语音识别', desc: '实时转写与动态热词', name: asrNames[settings.asr.provider], provider: settings.asr.provider, configured: settings.asr.has_credentials, key: connectivityKey('asr') },
    { id: 'llm', icon: Sparkles, color: 'bg-violet-500/10 text-violet-600 dark:text-violet-300', title: '解释与纪要', desc: '人话解释、追问与会议纪要', name: primary?.name, provider: primary?.provider, configured: primary?.provider === 'ollama' || !!primary?.has_api_key, key: connectivityKey('llm', settings.llm.primary_profile_id) },
    { id: 'embedding', icon: Layers, color: 'bg-success-soft text-status-success', title: '知识库向量化', desc: '生成文档与查询向量', name: settings.embedding.model, provider: settings.embedding.provider, configured: settings.embedding.provider === 'ollama' || settings.embedding.has_api_key, key: connectivityKey('embedding') }
  ] as const;
  return (
    <div data-testid="settings-page" className="mc-settings flex h-full min-h-0 w-full overflow-hidden bg-surface text-ink-primary">
      <aside aria-label="设置分类导航" data-testid="settings-sidebar" className="mc-settings-rail flex shrink-0 flex-col overflow-y-auto border-hairline bg-surface md:border-r">
        <h1 className="px-3 text-xl font-semibold">系统设置</h1>
        <nav className="flex flex-col gap-1">
          {SETTINGS_CATEGORIES.map(({ id, label, icon: Icon, description }) => (
            <div key={id}>
              {id === 'providers' || id === 'explain' || id === 'diagnostics' ? (
                <h2 className="mb-2 mt-5 px-3 text-xs font-medium text-ink-muted">
                  {id === 'providers' ? '基础配置' : id === 'explain' ? '使用偏好' : '系统与接入'}
                </h2>
              ) : null}
              <button type="button" className="mc-settings-nav" data-testid={`settings-nav-${id}`}
                title={description} aria-current={activeCategory === id ? 'page' : undefined}
                onClick={() => { setActiveCategory(id); setScopeOpen(false); }}>
                <Icon size={18} aria-hidden />{label}
              </button>
            </div>
          ))}
        </nav>
        <div className="mt-auto pt-5">
          <div className="border-t border-hairline pt-3">
            <button type="button" className="mc-settings-nav" data-testid="settings-import-btn"
              title={canTransferSettings ? '保留本机的音频与网络设置' : '配置导入仅在桌面客户端中可用'}
              disabled={transferDisabled} onClick={() => void handleStartImportSettings()}>
              {pickingImportFile ? <Loader2 size={18} className="animate-spin" /> : <FileInput size={18} />}导入配置
            </button>
            <button type="button" className="mc-settings-nav" data-testid="settings-export-btn"
              title={canTransferSettings ? '导出加密备份或脱敏模板' : '配置导出仅在桌面客户端中可用'}
              disabled={transferDisabled} onClick={() => { setExportError(null); setExportModalOpen(true); }}>
              <FileOutput size={18} />导出配置
            </button>
          </div>
        </div>
      </aside>
      <section key={activeCategory} className="min-h-0 min-w-0 flex-1 overflow-y-auto">
        <div data-testid="settings-content-container" className="mc-settings-content flex min-h-full w-full flex-col gap-5">


          {!bridgeAvailable &&
            !isFigmaDemoRoute() &&
            (activeCategory === 'providers' || activeCategory === 'network') ? (
            <div className="flex items-start gap-2.5 rounded-xl border border-status-warning/30 bg-status-warning/10 px-4 py-3 text-xs text-amber-800 dark:text-amber-200">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-status-warning" />
              <span>
                当前处于浏览器预览模式，您可以在界面中体验配置项，密钥加密存储与本地引擎联动需在桌面客户端中运行。
              </span>
            </div>
          ) : null}

          {error ? (
            <div
              role="alert"
              className="flex items-center gap-2 rounded-xl border border-status-danger/30 bg-status-danger/10 px-4 py-3 text-xs font-medium text-rose-700 dark:text-rose-300"
            >
              <XCircle className="h-4 w-4 shrink-0 text-status-danger" />
              <span>{error}</span>
            </div>
          ) : null}

          {activeCategory === 'providers' ? (
            <div className="flex flex-1 flex-col gap-5" data-testid="settings-panel-providers">
              <SettingsPageHeader title="模型与服务商"
                description={advancedMode ? '为语音识别、主备解释模型和向量服务分别选择提供商。' : '按会议任务选择服务，分别确认每条连接。'}
                badge={mockActive && !isProduction ? <MockModeBadge compact /> : undefined}
                actions={<div className="inline-flex gap-1 rounded-lg bg-subtle p-1">
                  {['推荐组合', '高级混搭'].map((name, idx) => {
                    const selected = advancedMode === (idx === 1);
                    return <button type="button" key={name}
                      data-testid={!selected ? 'settings-advanced-mode-toggle' : undefined}
                      aria-pressed={selected} className={cn('rounded-md px-3 py-1.5 text-[13px] font-medium', selected ? 'bg-surface text-ink-primary shadow-soft' : 'text-ink-muted hover:text-ink-primary')}
                      onClick={() => { if (idx === 1) openAdvanced('asr'); else setAdvancedMode(false); }}>{name}</button>;
                  })}
                </div>}
              />
              {!advancedMode ? (
                <div className="space-y-6" data-testid="provider-hub-view">
                  {isProduction && (!serviceList[0].configured || !serviceList[1].configured || serviceList.slice(0, 2).some(s => s.provider === 'mock')) ? (
                    <SettingsNoticeStrip tone="info" icon={<Info size={16} />}>先完成语音识别和解释模型配置。需要检索知识库时，再配置向量模型。</SettingsNoticeStrip>
                  ) : null}
                  <div>
                    <div className="mb-3 flex items-center justify-between">
                      <h3 className="text-base font-semibold">当前服务</h3>
                      <button type="button" className="flex items-center gap-1 text-[13px] font-medium text-brand" onClick={() => setActiveCategory('network')}>网络诊断<ChevronRight size={15} /></button>
                    </div>
                    <div className="divide-y divide-hairline rounded-xl border border-hairline px-5">
                      {serviceList.map(({ id, icon: Icon, color, title, desc, name, provider, configured, key }) => {
                        const simulated = provider === 'mock';
                        const result = connectivityResults[key];
                        const matched = result?.provider === provider;
                        return <section key={id} className="py-4">
                          <div className="mc-service">
                            <span className={cn('grid h-10 w-10 place-items-center rounded-xl', color)}><Icon size={21} /></span>
                            <div><h4 className="text-base font-semibold">{title}</h4><p className="mt-1 text-[13px] text-ink-secondary">{desc}</p></div>
                            <div className="mc-service-name truncate" title={name}>{simulated ? (isProduction ? '未选择服务商' : '本地模拟') : name || '未选择服务商'}</div>
                            <div className="mc-service-status">
                              <HubServiceStatusPill testId={`hub-service-status-${id}`} label={title}
                                testing={!!testingMap[key]} configured={!simulated && configured}
                                simulated={!isProduction && simulated}
                                result={matched && !(isProduction && simulated) ? result : undefined} error={connectivityErrors[key]} />
                            </div>
                            <button type="button" className="inline-flex items-center gap-1 text-[13px] font-medium text-ink-secondary hover:text-brand" aria-label={`管理${title}`} onClick={() => openAdvanced(id)}>管理<ChevronRight size={15} /></button>
                          </div>
                          {id === 'asr' && (
                            <div data-testid="provider-hub-volcengine" className="mc-service-form mt-5">
                              <div className="mc-formline">
                                <label className="min-w-0 text-[13px] font-medium text-ink-secondary">豆包识别模型
                                  <select id="hub-volc-engine" className={selectClass} data-testid="hub-volc-engine-select" aria-label="豆包识别模型与精修模式"
                                    value={settings.asr.provider === 'volcengine' && VOLCENGINE_ASR_MODELS.some(m => m.value === settings.asr.engine) ? settings.asr.engine : hubVolcEngine}
                                    onChange={e => { setHubVolcEngine(e.target.value); if (settings.asr.provider === 'volcengine') updateAsr({ engine: e.target.value }); }}>
                                    {VOLCENGINE_ASR_MODELS.map(m => <option key={m.value} value={m.value}>{m.label}</option>)}
                                  </select>
                                </label>
                                <ProviderKey id="hub-volc-key" label="豆包语音 API Key" value={hubVolcKey} onChange={setHubVolcKey} configured={!needsVolcKey} />
                                <Button disabled={!canCallApi || hubVolcApplying || hubApplying || !!testingMap[key]} aria-busy={hubVolcApplying}
                                  variant={needsVolcKey ? 'primary' : 'secondary'} data-testid="hub-volc-test-btn" onClick={() => void handleApplyVolcengineHub()}>
                                  {hubVolcApplying ? <Loader2 size={15} className="animate-spin" /> : <Zap size={15} />}
                                  {hubVolcApplying ? '测试中…' : settings.asr.provider !== 'volcengine' ? '切换至豆包并测试' : hubVolcKey || needsVolcKey ? '保存并测试' : '测试连通'}
                                </Button>
                              </div>
                              <div className="mt-4 flex flex-wrap items-center gap-2.5">
                                <Switch data-testid="hub-hotwords-enabled-switch" checked={settings.asr.hotwords_enabled !== false} onCheckedChange={checked => updateAsr({ hotwords_enabled: checked })} aria-label="动态热词注入" />
                                <span className="text-sm font-medium">动态热词</span>
                                <span className="text-[13px] text-ink-secondary">最多 100 个术语和标题词条，不含文档正文。</span>
                              </div>
                            </div>
                          )}
                        </section>;
                      })}
                    </div>
                  </div>
                  <div>
                    <h3 className="mb-3 text-base font-semibold">快速预设</h3>
                    <div className="mc-presets">
                      <button type="button" data-testid="provider-preset-volcengine" onClick={() => void handleApplyVolcengineAsrPreset()}><AudioLines size={19} className="text-brand" /><span>切换至豆包流式 ASR<small>优先使用二遍精修</small></span><ChevronRight size={15} /></button>
                      <button type="button" data-testid="provider-preset-tencent-deepseek" onClick={() => void handleApplyTencentDeepSeekPreset()}><Workflow size={19} className="text-violet-500" /><span>腾讯云 + DeepSeek<small>分别配置识别与解释</small></span><ChevronRight size={15} /></button>
                      <button type="button" data-testid="provider-preset-ollama" onClick={() => void handleApplyOllamaPreset()}><Laptop size={19} className="text-status-success" /><span>Ollama 本地离线<small>本机解释与向量服务</small></span><ChevronRight size={15} /></button>
                    </div>
                    <details className="mt-3 rounded-xl border border-hairline px-4" data-testid="provider-hub-dashscope">
                      <summary className="cursor-pointer py-3 text-[13px] font-medium">阿里云百炼 · 用一个 API Key 配置三项服务</summary>
                      <div className="space-y-4 pb-4">
                        <SettingsNoticeStrip tone="warning" icon={<AlertTriangle size={16} />}>应用后会将语音识别、解释模型和知识库向量服务全部切换到百炼。只需修改某项时，请使用高级混搭。</SettingsNoticeStrip>
                        <div className="mc-presets">
                          <label>语音识别<select className={selectClass} data-testid="hub-dashscope-asr-model" value={hubAsrModel} onChange={e => setHubAsrModel(e.target.value)}>{DASHSCOPE_ASR_MODELS.map(m => <option key={m.value} value={m.value}>{m.label}</option>)}</select></label>
                          <label>实时解释与纪要模型<select className={selectClass} data-testid="hub-dashscope-llm-model" value={hubLlmModel} onChange={e => setHubLlmModel(e.target.value)}>{DASHSCOPE_LLM_MODELS.map(m => <option key={m.value} value={m.value}>{m.label}</option>)}</select></label>
                          <label>知识库向量化模型<select className={selectClass} data-testid="hub-dashscope-embed-model" value={hubEmbedModel} onChange={e => setHubEmbedModel(e.target.value)}>{DASHSCOPE_EMBED_MODELS.map(m => <option key={m.value} value={m.value}>{m.label}</option>)}</select></label>
                        </div>
                        <div className="flex flex-wrap items-end gap-4">
                          <ProviderKey id="hub-dashscope-key" label="百炼统一 API Key" value={hubDashscopeKey} onChange={setHubDashscopeKey} configured={!!qwenProfile?.has_api_key} />
                          <Button variant="primary" data-testid="hub-dashscope-apply-btn" disabled={!canCallApi || hubApplying || hubVolcApplying} onClick={() => void handleApplyDashScopeHub()}>{hubApplying ? '测试中…' : '应用并测试三项服务'}</Button>
                        </div>
                      </div>
                    </details>
                    {!isProduction && <Button size="sm" variant="ghost" className="mt-2" data-testid="provider-preset-mock" onClick={() => void handleApplyMockPreset()}><FlaskConical size={16} />启用演示模式</Button>}
                  </div>
                </div>
              ) : (
                <div data-testid="provider-advanced-view">
                  <SettingsTabs value={providerSection} onChange={setProviderSection} label="高级混搭" options={[['asr', '语音识别'], ['llm', '解释大模型'], ['embedding', '知识库向量化']]} />

                  {/* Advanced 1: ASR */}
                  <section hidden={providerSection !== 'asr'} className="py-5">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div className="flex items-center gap-2">
                        <Mic className="h-4 w-4 text-brand dark:text-brand-hover" />
                        <h2 className="text-[15px] font-semibold text-ink-primary">
                          语音识别（ASR）
                        </h2>
                        {settings.asr.provider === 'mock' ? (
                          <MockModeBadge compact />
                        ) : null}
                      </div>
                      <Button
                        variant="secondary"
                        size="xs"
                        aria-busy={Boolean(testingMap[connectivityKey('asr')]) || undefined}
                        disabled={!canCallApi || Boolean(testingMap[connectivityKey('asr')])}
                        onClick={() => void handleTest('asr')}
                      >
                        {testingMap[connectivityKey('asr')] ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Sparkles className="h-3.5 w-3.5 text-brand dark:text-brand-hover" />
                        )}
                        <span>
                          {testingMap[connectivityKey('asr')] ? '测试连通中…' : '测试 ASR 连接'}
                        </span>
                      </Button>
                    </div>

                    <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-3">
                      <div>
                        <label
                          htmlFor="asr-provider"
                          className="block text-xs font-medium text-ink-secondary"
                        >
                          ASR 服务商
                        </label>
                        <select
                          id="asr-provider"
                          value={settings.asr.provider}
                          onChange={(e) => {
                            const nextProvider = e.target.value;
                            const currentEngine = settings.asr.engine.trim();
                            if (nextProvider === 'volcengine') {
                              const validVolc = VOLCENGINE_ASR_MODELS.some(
                                (m) => m.value === currentEngine,
                              );
                              updateAsr({
                                provider: nextProvider,
                                ...(validVolc ? {} : { engine: 'seedasr_twopass' }),
                              });
                            } else if (nextProvider === 'dashscope') {
                              const validDash = DASHSCOPE_ASR_MODELS.some(
                                (m) => m.value === currentEngine,
                              );
                              updateAsr({
                                provider: nextProvider,
                                ...(validDash
                                  ? {}
                                  : { engine: 'paraformer-realtime-v2' }),
                              });
                            } else if (nextProvider === 'tencent') {
                              const shouldSwitchEngine =
                                !currentEngine ||
                                currentEngine.startsWith('paraformer') ||
                                currentEngine.startsWith('fun-asr') ||
                                currentEngine.startsWith('qwen3') ||
                                currentEngine.startsWith('seedasr') ||
                                currentEngine.startsWith('bigmodel');
                              updateAsr({
                                provider: nextProvider,
                                ...(shouldSwitchEngine ? { engine: '16k_zh' } : {}),
                              });
                            } else {
                              updateAsr({ provider: nextProvider });
                            }
                          }}
                          className={selectClass}
                        >
                          {!isProduction ? (
                            <option value="mock">演示模式（本地模拟）</option>
                          ) : settings.asr.provider === 'mock' ? (
                            <option value="mock" disabled>
                              未配置（请选择真实 ASR 服务商）
                            </option>
                          ) : null}
                          <option value="volcengine">
                            火山引擎豆包大模型流式识别（Seed-ASR · 推荐）
                          </option>
                          <option value="dashscope">
                            阿里云百炼实时语音识别（Qwen3 / Paraformer）
                          </option>
                          <option value="tencent">腾讯云实时语音识别</option>
                        </select>
                      </div>

                      {settings.asr.provider === 'dashscope' ? (
                        <div>
                          <span className="block text-xs font-medium text-ink-secondary">
                            鉴权方式
                          </span>
                          <div className="mt-1.5 rounded-lg bg-brand-soft px-3 py-2 text-xs text-brand dark:text-brand-hover">
                            无需 AppID，填写阿里云百炼 API Key（sk-...）即可。
                          </div>
                        </div>
                      ) : settings.asr.provider === 'volcengine' ? (
                        <div>
                          <label
                            htmlFor="asr-app-id"
                            className="block text-xs font-medium text-ink-secondary"
                          >
                            火山引擎 APP ID（新版 API Key 留空）
                          </label>
                          <Input
                            id="asr-app-id"
                            data-testid="asr-app-id-input"
                            value={settings.asr.app_id ?? ''}
                            onChange={(e) => updateAsr({ app_id: e.target.value })}
                            placeholder="新版豆包语音控制台用 API Key 时留空；仅旧版 Access Token 填写"
                            className="mt-1.5"
                          />
                        </div>
                      ) : (
                        <div>
                          <label
                            htmlFor="asr-app-id"
                            className="block text-xs font-medium text-ink-secondary"
                          >
                            腾讯云 AppID
                          </label>
                          <Input
                            id="asr-app-id"
                            data-testid="asr-app-id-input"
                            value={settings.asr.app_id ?? ''}
                            onChange={(e) => updateAsr({ app_id: e.target.value })}
                            placeholder="例如：1250000000"
                            className="mt-1.5"
                          />
                        </div>
                      )}

                      <div>
                        <label
                          htmlFor="asr-engine"
                          className="block text-xs font-medium text-ink-secondary"
                        >
                          识别引擎模型
                        </label>
                        {settings.asr.provider === 'volcengine' ? (
                          <select
                            id="asr-engine"
                            data-testid="asr-volcengine-engine-select"
                            value={
                              VOLCENGINE_ASR_MODELS.some(
                                (m) => m.value === settings.asr.engine,
                              )
                                ? settings.asr.engine
                                : 'seedasr_twopass'
                            }
                            onChange={(e) => updateAsr({ engine: e.target.value })}
                            className={selectClass}
                          >
                            {VOLCENGINE_ASR_MODELS.map((m) => (
                              <option key={m.value} value={m.value}>
                                {m.label}
                              </option>
                            ))}
                          </select>
                        ) : settings.asr.provider === 'dashscope' ? (
                          <select
                            id="asr-engine"
                            value={
                              DASHSCOPE_ASR_MODELS.some((m) => m.value === settings.asr.engine)
                                ? settings.asr.engine
                                : 'paraformer-realtime-v2'
                            }
                            onChange={(e) => updateAsr({ engine: e.target.value })}
                            className={selectClass}
                          >
                            {DASHSCOPE_ASR_MODELS.map((m) => (
                              <option key={m.value} value={m.value}>
                                {m.label} ({m.value})
                              </option>
                            ))}
                          </select>
                        ) : (
                          <Input
                            id="asr-engine"
                            value={settings.asr.engine}
                            onChange={(e) => updateAsr({ engine: e.target.value })}
                            placeholder="16k_zh"
                            className="mt-1.5"
                          />
                        )}
                      </div>
                    </div>

                    <div className="mt-4 flex items-center justify-between gap-3 rounded-xl border border-callout-border bg-callout px-4 py-3">
                      <div>
                        <div className="text-xs font-semibold text-ink-primary">
                          启用业务术语与关联知识库热词增强
                        </div>
                        <p className="mt-0.5 text-[11px] leading-relaxed text-ink-secondary">
                          开会自动聚合「启用术语表 + 会议标题 + 关联知识库文档/章节标题」（上限 100 词）；仅热词链路不发送文档正文，导入分块等其他链路仍会发送文档内容（见「系统诊断与安全 → 数据发送范围」）
                        </p>
                      </div>
                      <Switch
                        checked={settings.asr.hotwords_enabled}
                        onCheckedChange={(checked) =>
                          updateAsr({ hotwords_enabled: checked })
                        }
                        aria-label="启用业务术语热词增强"
                      />
                    </div>

                    {/* Encrypted ASR Credentials */}
                    <div className="mt-4 rounded-xl border border-hairline bg-canvas/75 p-4">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2 text-xs font-medium text-ink-primary">
                          <KeyRound className="h-3.5 w-3.5 text-ink-muted" />
                          <span>
                            {settings.asr.provider === 'volcengine'
                              ? '火山引擎 API Key / Access Token（本机加密保护）'
                              : settings.asr.provider === 'dashscope'
                                ? '阿里云百炼 API Key（本机加密保护）'
                                : '语音识别密钥凭证（本机加密保护）'}
                          </span>
                        </div>
                        <Badge
                          variant={settings.asr.has_credentials ? 'success' : 'default'}
                          size="sm"
                          shape="pill"
                        >
                          {settings.asr.has_credentials ? '已加密配置' : '未配置密钥'}
                        </Badge>
                      </div>

                      {settings.asr.provider === 'volcengine' ? (
                        <div className="mt-3 space-y-1.5">
                          <Input
                            type="password"
                            autoComplete="off"
                            inputSize="sm"
                            data-testid="asr-volcengine-token-input"
                            value={asrSecretKey}
                            onChange={(e) => setAsrSecretKey(e.target.value)}
                            placeholder="输入新版豆包语音控制台 API Key（推荐，APP ID 留空）或旧版 Access Token"
                          />
                          <p className="text-[11px] text-ink-muted">
                            新版豆包语音控制台请从「控制台 → API Key 管理」复制 API Key 并保持上方 APP ID 留空；切换 ASR 服务商后请重新粘贴密钥并点击「加密保存并同步」。
                          </p>
                        </div>
                      ) : settings.asr.provider === 'dashscope' ? (
                        <div className="mt-3">
                          <Input
                            type="password"
                            autoComplete="off"
                            inputSize="sm"
                            data-testid="asr-dashscope-key-input"
                            value={asrSecretKey}
                            onChange={(e) => setAsrSecretKey(e.target.value)}
                            placeholder="输入阿里云百炼 API Key（sk-...，保存后不回显明文）"
                          />
                        </div>
                      ) : (
                        <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
                          <Input
                            type="password"
                            autoComplete="off"
                            inputSize="sm"
                            value={asrSecretId}
                            onChange={(e) => setAsrSecretId(e.target.value)}
                            placeholder="输入 SecretId（保存后不回显明文）"
                          />
                          <Input
                            type="password"
                            autoComplete="off"
                            inputSize="sm"
                            value={asrSecretKey}
                            onChange={(e) => setAsrSecretKey(e.target.value)}
                            placeholder="输入 SecretKey（保存后不回显明文）"
                          />
                        </div>
                      )}

                      <div className="mt-3 flex flex-wrap gap-2">
                        <Button
                          variant="primary"
                          size="xs"
                          disabled={
                            !bridge ||
                            !asrSecretKey.trim() ||
                            (settings.asr.provider !== 'dashscope' &&
                              settings.asr.provider !== 'volcengine' &&
                              !asrSecretId.trim())
                          }
                          onClick={() => void handleSaveAsrSecret()}
                        >
                          加密保存并同步
                        </Button>
                        {settings.asr.has_credentials ? (
                          <Button
                            variant="danger-soft"
                            size="xs"
                            disabled={!bridge}
                            onClick={() => void handleClearAsrSecret()}
                          >
                            清除 ASR 密钥
                          </Button>
                        ) : null}
                      </div>
                    </div>

                    <ConnectivityResultBanner
                      result={connectivityResults[connectivityKey('asr')]}
                      error={connectivityErrors[connectivityKey('asr')]}
                    />
                  </section>

                  {/* Advanced 2: Multi-LLM Profiles */}
                  <section hidden={providerSection !== 'llm'} className="py-5">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div className="flex items-center gap-2">
                        <Cpu className="h-4 w-4 text-brand dark:text-brand-hover" />
                        <h2 className="text-[15px] font-semibold text-ink-primary">
                          多 LLM 模型档案
                        </h2>
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {LLM_PROFILE_PRESETS.filter(
                          (preset) => !isProduction || preset.templateKey !== 'mock',
                        ).map((preset) => (
                          <Button
                            key={preset.templateKey}
                            variant="secondary"
                            size="xs"
                            onClick={() => addLlmProfileFromPreset(preset.templateKey)}
                            title={preset.description}
                          >
                            <Plus className="h-3 w-3" />
                            <span>{preset.label}</span>
                          </Button>
                        ))}
                      </div>
                    </div>

                    <div className="mt-4 grid grid-cols-1 gap-4 rounded-xl bg-subtle/50 p-4 md:grid-cols-2">
                      <div>
                        <label
                          htmlFor="llm-primary-profile"
                          className="block text-xs font-medium text-ink-secondary"
                        >
                          主用模型档案（Primary）
                        </label>
                        <select
                          id="llm-primary-profile"
                          value={settings.llm.primary_profile_id}
                          onChange={(e) => setPrimaryLlmProfile(e.target.value)}
                          className={selectClass}
                        >
                          {settings.llm.profiles.map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.name} ({p.provider})
                            </option>
                          ))}
                        </select>
                      </div>

                      <div>
                        <label
                          htmlFor="llm-fallback-profile"
                          className="block text-xs font-medium text-ink-secondary"
                        >
                          备选切换档案（Fallback）
                        </label>
                        <select
                          id="llm-fallback-profile"
                          value={settings.llm.fallback_profile_id ?? ''}
                          onChange={(e) =>
                            setFallbackLlmProfile(e.target.value ? e.target.value : null)
                          }
                          className={selectClass}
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

                    <div className="mt-4 space-y-3">
                      {settings.llm.profiles.map((profile) => {
                        const isPrimary = profile.id === settings.llm.primary_profile_id;
                        const isFallback = profile.id === settings.llm.fallback_profile_id;
                        const testKey = connectivityKey('llm', profile.id);
                        const isTesting = Boolean(testingMap[testKey]);

                        return (
                          <div
                            key={profile.id}
                            className={cn(
                              'rounded-xl border p-4',
                              isPrimary
                                ? 'border-brand/35 bg-brand-soft/20'
                                : 'border-hairline bg-surface',
                            )}
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="font-mono text-xs text-ink-muted">
                                  #{profile.id}
                                </span>
                                {isPrimary ? (
                                  <Badge variant="brand" size="sm" shape="pill">
                                    主用
                                  </Badge>
                                ) : null}
                                {isFallback ? (
                                  <Badge variant="default" size="sm" shape="pill">
                                    备选
                                  </Badge>
                                ) : null}
                                {profile.provider === 'mock' ? (
                                  <MockModeBadge compact />
                                ) : null}
                              </div>

                              <div className="flex items-center gap-1.5">
                                <Button
                                  variant="secondary"
                                  size="xs"
                                  aria-busy={isTesting || undefined}
                                  disabled={!canCallApi || isTesting}
                                  onClick={() => void handleTest('llm', profile.id)}
                                >
                                  {isTesting ? (
                                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                  ) : (
                                    <Sparkles className="h-3.5 w-3.5 text-brand dark:text-brand-hover" />
                                  )}
                                  <span>{isTesting ? '测试连通中…' : '测试连接'}</span>
                                </Button>

                                <Button
                                  variant="ghost"
                                  size="icon-sm"
                                  disabled={settings.llm.profiles.length <= 1}
                                  onClick={() => removeLlmProfile(profile.id)}
                                  title="删除该模型档案"
                                  aria-label={`删除模型档案 ${profile.name}`}
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </Button>
                              </div>
                            </div>

                            <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-4">
                              <div>
                                <label className="block text-[11px] font-medium text-ink-secondary">
                                  档案名称
                                </label>
                                <Input
                                  inputSize="sm"
                                  value={profile.name}
                                  onChange={(e) =>
                                    updateLlmProfile(profile.id, { name: e.target.value })
                                  }
                                  className="mt-1"
                                />
                              </div>

                              <div>
                                <label className="block text-[11px] font-medium text-ink-secondary">
                                  Provider 类型
                                </label>
                                <select
                                  value={profile.provider}
                                  onChange={(e) =>
                                    updateLlmProfile(profile.id, {
                                      provider: e.target.value,
                                    })
                                  }
                                  className="mt-1 h-[30px] w-full rounded-lg border border-border-soft bg-surface px-2.5 text-xs text-ink-primary focus:border-brand focus:outline-none"
                                >
                                  {!isProduction ? (
                                    <option value="mock">mock (演示)</option>
                                  ) : profile.provider === 'mock' ? (
                                    <option value="mock" disabled>
                                      未配置（请选择真实模型）
                                    </option>
                                  ) : null}
                                  <option value="deepseek">deepseek</option>
                                  <option value="qwen">qwen (通义千问)</option>
                                  <option value="gemini">gemini</option>
                                  <option value="ollama">ollama (本机)</option>
                                  <option value="openai_compatible">openai_compatible</option>
                                </select>
                              </div>

                              <div>
                                <label className="block text-[11px] font-medium text-ink-secondary">
                                  Base URL
                                </label>
                                <Input
                                  inputSize="sm"
                                  value={profile.base_url}
                                  onChange={(e) =>
                                    updateLlmProfile(profile.id, {
                                      base_url: e.target.value,
                                    })
                                  }
                                  placeholder="https://api.deepseek.com/v1"
                                  className="mt-1"
                                />
                              </div>

                              <div>
                                <label className="block text-[11px] font-medium text-ink-secondary">
                                  Model 名称
                                </label>
                                <Input
                                  inputSize="sm"
                                  value={profile.model}
                                  onChange={(e) =>
                                    updateLlmProfile(profile.id, { model: e.target.value })
                                  }
                                  placeholder="deepseek-chat"
                                  className="mt-1"
                                />
                              </div>
                            </div>

                            <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg bg-subtle/50 px-3 py-2">
                              <KeyRound className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
                              <Badge
                                variant={profile.has_api_key ? 'success' : 'default'}
                                size="sm"
                                shape="pill"
                              >
                                {profile.has_api_key ? 'API Key 已加密存储' : '未设置 API Key'}
                              </Badge>
                              <Input
                                type="password"
                                autoComplete="off"
                                inputSize="sm"
                                value={llmKeyDrafts[profile.id] ?? ''}
                                onChange={(e) =>
                                  setLlmKeyDrafts((prev) => ({
                                    ...prev,
                                    [profile.id]: e.target.value,
                                  }))
                                }
                                placeholder="输入新 API Key（仅加密保存）"
                                className="min-w-[180px] flex-1"
                              />
                              <Button
                                variant="primary"
                                size="xs"
                                disabled={!bridge || !(llmKeyDrafts[profile.id] ?? '').trim()}
                                onClick={() => void handleSaveLlmKey(profile.id)}
                              >
                                加密保存
                              </Button>
                              {profile.has_api_key ? (
                                <Button
                                  variant="danger-soft"
                                  size="xs"
                                  disabled={!bridge}
                                  onClick={() => void handleClearLlmKey(profile.id)}
                                >
                                  清除
                                </Button>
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

                  {/* Advanced 3: Embedding */}
                  <section hidden={providerSection !== 'embedding'} className="py-5">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div className="flex items-center gap-2">
                        <Sparkles className="h-4 w-4 text-brand dark:text-brand-hover" />
                        <h2 className="text-[15px] font-semibold text-ink-primary">
                          Embedding 向量模型
                        </h2>
                        {settings.embedding.provider === 'mock' ? (
                          <MockModeBadge compact />
                        ) : null}
                      </div>
                      <Button
                        variant="secondary"
                        size="xs"
                        aria-busy={Boolean(testingMap[connectivityKey('embedding')]) || undefined}
                        disabled={
                          !canCallApi ||
                          Boolean(testingMap[connectivityKey('embedding')])
                        }
                        onClick={() => void handleTest('embedding')}
                      >
                        {testingMap[connectivityKey('embedding')] ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Sparkles className="h-3.5 w-3.5 text-brand dark:text-brand-hover" />
                        )}
                        <span>
                          {testingMap[connectivityKey('embedding')]
                            ? '测试连通中…'
                            : '测试 Embedding 连接'}
                        </span>
                      </Button>
                    </div>

                    <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-3">
                      <div>
                        <label
                          htmlFor="embed-provider"
                          className="block text-xs font-medium text-ink-secondary"
                        >
                          Embedding 服务商
                        </label>
                        <select
                          id="embed-provider"
                          value={settings.embedding.provider}
                          onChange={(e) =>
                            updateEmbedding({ provider: e.target.value })
                          }
                          className={selectClass}
                        >
                          {!isProduction ? (
                            <option value="mock">演示模式（本地模拟）</option>
                          ) : settings.embedding.provider === 'mock' ? (
                            <option value="mock" disabled>
                              未配置（请选择真实向量服务）
                            </option>
                          ) : null}
                          <option value="qwen">通义千问 Embedding</option>
                          <option value="openai_compatible">OpenAI 兼容接口</option>
                          <option value="ollama">Ollama 本地 Embedding</option>
                        </select>
                      </div>

                      <div>
                        <label
                          htmlFor="embed-base-url"
                          className="block text-xs font-medium text-ink-secondary"
                        >
                          Base URL
                        </label>
                        <Input
                          id="embed-base-url"
                          value={settings.embedding.base_url}
                          onChange={(e) =>
                            updateEmbedding({ base_url: e.target.value })
                          }
                          placeholder={DASHSCOPE_COMPAT_BASE_URL}
                          className="mt-1.5"
                        />
                      </div>

                      <div>
                        <label
                          htmlFor="embed-model"
                          className="block text-xs font-medium text-ink-secondary"
                        >
                          模型名称
                        </label>
                        <Input
                          id="embed-model"
                          value={settings.embedding.model}
                          onChange={(e) =>
                            updateEmbedding({ model: e.target.value })
                          }
                          placeholder="text-embedding-v4"
                          className="mt-1.5"
                        />
                      </div>
                    </div>

                    <div className="mt-4 flex flex-wrap items-center gap-2 rounded-lg bg-subtle/50 px-3 py-2.5">
                      <KeyRound className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
                      <Badge
                        variant={settings.embedding.has_api_key ? 'success' : 'default'}
                        size="sm"
                        shape="pill"
                      >
                        {settings.embedding.has_api_key
                          ? 'Embedding Key 已加密存储'
                          : '未配置 API Key'}
                      </Badge>
                      <Input
                        type="password"
                        autoComplete="off"
                        inputSize="sm"
                        value={embeddingKeyDraft}
                        onChange={(e) => setEmbeddingKeyDraft(e.target.value)}
                        placeholder="输入 Embedding API Key（加密保存不回显）"
                        className="min-w-[200px] flex-1"
                      />
                      <Button
                        variant="primary"
                        size="xs"
                        disabled={!bridge || !embeddingKeyDraft.trim()}
                        onClick={() => void handleSaveEmbeddingKey()}
                      >
                        加密保存
                      </Button>
                      {settings.embedding.has_api_key ? (
                        <Button
                          variant="danger-soft"
                          size="xs"
                          disabled={!bridge}
                          onClick={() => void handleClearEmbeddingKey()}
                        >
                          清除
                        </Button>
                      ) : null}
                    </div>

                    <ConnectivityResultBanner
                      result={connectivityResults[connectivityKey('embedding')]}
                      error={connectivityErrors[connectivityKey('embedding')]}
                    />
                  </section>
                </div>
              )}
              <div className="mt-auto flex flex-wrap items-center gap-3 border-t border-hairline pt-4 text-[13px] text-ink-secondary">
                <Lock size={15} />密钥由本机系统加密保存
                <button type="button" className="mr-auto text-brand" onClick={() => { setScopeOpen(true); setActiveCategory('diagnostics'); }}>查看数据发送范围</button>
                <Button variant="ghost" size="sm" disabled={!canCallApi || loading} onClick={() => {
                  setHubVolcKey(''); setHubDashscopeKey('');
                  if (apiClient) void loadSettings(apiClient);
                }}>重新加载配置</Button>
                <Button size="sm" aria-busy={saving} disabled={!canCallApi || saving} onClick={() => void handleSaveNonSensitive()}>
                  {saving ? '保存中…' : dirty ? '保存更改 *' : '保存更改'}
                </Button>
              </div>
            </div>
          ) : null}

          {activeCategory === 'network' ? <NetworkSettingsPanel /> : null}

          {/* ================================================================ */}
          {/* TAB 2: 音频与采集                                                 */}
          {/* ================================================================ */}
          {activeCategory === 'audio' ? (
            <AudioSettingsPanel
              apiClient={apiClient}
              canCallApi={canCallApi}
              audioSettings={settings.audio}
              audioDevices={audioDevices}
              loadingAudioDevices={loadingAudioDevices}
              audioDevicesError={audioDevicesError}
              outputDeviceOptions={outputDeviceOptions}
              inputDeviceOptions={inputDeviceOptions}
              hasCurrentOutputOption={hasCurrentOutputOption}
              hasCurrentInputOption={hasCurrentInputOption}
              voiceprintSpeakers={voiceprintSpeakers}
              voiceprintLoading={voiceprintLoading}
              voiceprintError={voiceprintError}
              onRefreshAudioDevices={() => void handleRefreshAudioDevices()}
              onUpdateAudio={updateAudio}
              onRefreshVoiceprints={() => void loadVoiceprintSpeakers()}
            />
          ) : null}

          {/* ================================================================ */}
          {/* TAB 3: 解释与分段                                                 */}
          {/* ================================================================ */}
          {activeCategory === 'explain' ? (
            <ExplainSettingsPanel
              explainSettings={settings.explain}
              onUpdateExplain={updateExplain}
            />
          ) : null}

          {/* ================================================================ */}
          {/* TAB 4: 外观与快捷键                                               */}
          {/* ================================================================ */}
          {activeCategory === 'appearance' ? (
            <AppearanceSettingsPanel
              theme={theme}
              sidebarCollapsed={sidebarCollapsed}
              onChangeTheme={setTheme}
              onChangeSidebarCollapsed={setSidebarCollapsed}
            />
          ) : null}

          {/* ================================================================ */}
          {/* TAB 5: 系统诊断与安全 (Technical details live ONLY here)           */}
          {/* ================================================================ */}
          {activeCategory === 'diagnostics' ? (
            <DiagnosticsSettingsPanel
              scopeOpen={scopeOpen}
              settings={settings}
              connection={connection}
              appStatus={appStatus}
              wsState={wsState}
              bridgeAvailable={bridgeAvailable}
              hasBridge={Boolean(bridge)}
              hasApiClient={Boolean(apiClient)}
              canOpenLogsDir={Boolean(bridge?.openLogsDirectory)}
              canCheckUpdates={Boolean(bridge?.checkForUpdates)}
              encryptionEnabled={encryptionEnabled}
              restartingEngine={restartingEngine}
              confirmClearAll={confirmClearAll}
              clearingAllSecrets={clearingAllSecrets}
              openingLogsDir={openingLogsDir}
              exportingDiagnostics={exportingDiagnostics}
              diagnosticsExportStatus={diagnosticsExportStatus}
              updateState={updateState}
              checkingUpdate={checkingUpdate}
              onRestartEngine={() => void handleRestartEngine()}
              onOpenLogsDirectory={() => void handleOpenLogsDirectory()}
              onExportDiagnostics={() => void handleExportDiagnostics()}
              onSetConfirmClearAll={setConfirmClearAll}
              onClearAllSecrets={() => void handleClearAllSecrets()}
              onCheckForUpdates={() => void handleCheckForUpdates()}
              onInstallUpdateNow={() => void handleInstallUpdateNow()}
              onDeferUpdateInstall={() => void handleDeferUpdateInstall()}
            />
          ) : null}

          {activeCategory === 'mcp' ? <McpSettingsPanel /> : null}
          {activeCategory !== 'providers' && activeCategory !== 'network' && activeCategory !== 'mcp' && (saving || dirty) ? (
            <div className="flex justify-end">
              <Button size="sm" disabled={!canCallApi || saving} onClick={() => void handleSaveNonSensitive()}>{saving ? '保存中…' : '保存更改'}</Button>
            </div>
          ) : null}
        </div>
      </section>

      <ExportSettingsModal
        open={exportModalOpen}
        onOpenChange={(next) => {
          setExportModalOpen(next);
          if (!next) {
            setExportError(null);
          }
        }}
        savedSecretCount={savedSecretCount}
        encryptionAvailable={encryptionEnabled}
        busy={exportingSettings}
        error={exportError}
        onClearError={() => setExportError(null)}
        onConfirmExport={handleConfirmExportSettings}
      />

      <ImportSettingsModal
        pending={pendingImport}
        onClose={() => {
          setPendingImport(null);
          setImportError(null);
        }}
        busy={importingSettings}
        error={importError}
        onClearError={() => setImportError(null)}
        onConfirmImport={handleConfirmImportSettings}
      />
    </div>
  );
}
