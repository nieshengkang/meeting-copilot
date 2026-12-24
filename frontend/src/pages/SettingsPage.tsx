import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  Download,
  Eye,
  EyeOff,
  FolderOpen,
  Lock,
  Cpu,
  FlaskConical,
  Globe2,
  KeyRound,
  Keyboard,
  Loader2,
  Mic,
  Monitor,
  Moon,
  Palette,
  PlugZap,
  Plus,
  RefreshCw,
  Search,
  Server,
  ShieldCheck,
  Sliders,
  Sparkles,
  Sun,
  Trash2,
  Volume2,
  XCircle,
} from 'lucide-react';
import { toast } from 'sonner';
import { MockModeBadge } from '../components/MockModeBadge';
import {
  DataSendScopeList,
  DataSendTargetSummaryList,
  classifyServiceConfiguration,
  serviceConfigurationKindLabel,
} from '../components/meeting/PrivacyConsentModal';
import { GlobalShortcutsCard } from '../components/settings/GlobalShortcutsCard';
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
  Slider,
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
import { type ThemeMode, useThemeStore } from '../stores/themeStore';
import { isFigmaDemoRoute } from '../utils/figmaDemoSeed';
import {
  LLM_PROFILE_PRESETS,
  type AppSettings,
  type ConnectivityTestResponse,
  type ExplainVerbosity,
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
    description: '配置本机直连/系统代理/自定义代理与网络诊断',
    shortDesc: '直连优先 / 系统代理 / 诊断',
    icon: Globe2,
  },
  {
    id: 'audio',
    label: '音频与采集',
    description: '选择会议扬声器回采设备与个人麦克风输入通道',
    shortDesc: '双路扬声器回采与麦克风通道',
    icon: Volume2,
  },
  {
    id: 'explain',
    label: '解释与分段',
    description: '自定义人话解释详略档位与语义切分触发灵敏度',
    shortDesc: '详略档位与 90 字切分阈值',
    icon: Sliders,
  },
  {
    id: 'appearance',
    label: '外观与快捷键',
    description: '切换浅色/暗黑办公主题、导航形态与常用快捷键',
    shortDesc: '浅色/暗黑主题与 Alt+Shift+* 热键',
    icon: Palette,
  },
  {
    id: 'diagnostics',
    label: '系统诊断与安全',
    description: '查看本地引擎运行状态、加密保护详情与密钥管理',
    shortDesc: '本地引擎状态与密钥加密管理',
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

const VERBOSITY_CARDS: ReadonlyArray<{
  value: ExplainVerbosity;
  title: string;
  desc: string;
}> = [
  {
    value: 'concise',
    title: '简洁模式',
    desc: '只保留「他在说什么」与「你可以问」，适合高节奏会议快速扫读',
  },
  {
    value: 'standard',
    title: '标准模式',
    desc: '完整输出四块结构：复述、业务逻辑、历史需求关系与追问建议',
  },
  {
    value: 'detailed',
    title: '详细模式',
    desc: '深度拆解业务边界、角色流转与潜在风险推演',
  },
];

const THEME_CARDS: ReadonlyArray<{
  value: ThemeMode;
  label: string;
  desc: string;
  icon: typeof Sun;
}> = [
  {
    value: 'light',
    label: '浅色模式',
    desc: '飞书柔和暖灰浅色办公界面（默认）',
    icon: Sun,
  },
  {
    value: 'dark',
    label: '暗黑模式',
    desc: '低眩光深灰暗色界面，适合长时间参会',
    icon: Moon,
  },
  {
    value: 'system',
    label: '跟随系统',
    desc: '自动同步操作系统深浅外观切换',
    icon: Monitor,
  },
];

const KEYBOARD_SHORTCUTS: ReadonlyArray<{
  keys: string[];
  action: string;
  scope: string;
}> = [
  { keys: ['Ctrl', 'K'], action: '打开全局命令面板（跳转页面 / 切主题）', scope: '全局' },
  { keys: ['Ctrl', 'Shift', 'M'], action: '切换置顶半透明悬浮窗', scope: '全局' },
  { keys: ['Ctrl', 'Shift', 'Q'], action: '快速聚焦会中追问输入框', scope: '实时会议' },
  { keys: ['Esc'], action: '逐层关闭弹窗、抽屉或退出全屏', scope: '实时会议' },
];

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

interface UpdateStateSnapshot {
  phase:
    | 'disabled'
    | 'idle'
    | 'checking'
    | 'available'
    | 'not-available'
    | 'downloading'
    | 'downloaded'
    | 'error';
  configured: boolean;
  feedUrl: string | null;
  currentVersion: string;
  availableVersion: string | null;
  progressPercent: number | null;
  message: string;
  error: string | null;
  checkedAt: number | null;
  installDeferred: boolean;
  installOnQuit: boolean;
}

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
  testId: string;
  label: string;
  testing: boolean;
  configured: boolean;
  result?: ConnectivityTestResponse;
  error?: string;
}

function HubServiceStatusPill({
  testId,
  label,
  testing,
  configured,
  result,
  error,
}: HubServiceStatusPillProps) {
  if (testing) {
    return (
      <Badge variant="brand" size="sm" shape="pill" data-testid={testId}>
        <Loader2 className="h-3 w-3 animate-spin" />
        <span>{label}：测通中…</span>
      </Badge>
    );
  }
  if (error) {
    return (
      <Badge variant="danger" size="sm" shape="pill" data-testid={testId} title={error}>
        <XCircle className="h-3 w-3" />
        <span>{label}：失败</span>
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
          {label}：{result.ok ? `已连通 ${result.latency_ms}ms` : '连接异常'}
        </span>
      </Badge>
    );
  }
  return (
    <Badge
      variant={configured ? 'success' : 'default'}
      size="sm"
      shape="pill"
      data-testid={testId}
    >
      <span>
        {label}：{configured ? '已配置' : '待配置'}
      </span>
    </Badge>
  );
}

export function SettingsPage({
  onOpenCommandPalette,
}: {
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
  const resolvedTheme = useThemeStore((s) => s.resolvedTheme);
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
    useState<SettingsCategoryId>('providers');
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
  const [showVolcKey, setShowVolcKey] = useState(false);
  const [showDashscopeKey, setShowDashscopeKey] = useState(false);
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
    setAdvancedMode(true);
    if (apiClient) {
      await saveSettings(apiClient).catch(() => undefined);
    }
    toast.info('已切换为「火山引擎豆包大模型流式 ASR（二遍精修）」，请填写 APP ID 与 Access Token');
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
  const dashscopeLlmTestKey = qwenProfile
    ? connectivityKey('llm', qwenProfile.id)
    : connectivityKey('llm', settings.llm.primary_profile_id);

  const selectClass =
    'mt-1.5 h-9 w-full rounded-lg border border-border-soft bg-surface px-3 text-sm text-ink-primary shadow-soft transition-colors focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20';

  return (
    <div
      data-testid="settings-page"
      className="flex h-full min-h-0 w-full flex-col overflow-hidden bg-[#F4F7FC] dark:bg-canvas"
    >
      {/* Xiaoqi Screen 07: Transparent Top Header (centered Ctrl+K search + right export/import + theme toggle, clears Win11 controls) */}
      <header className="relative flex h-[58px] shrink-0 items-center justify-between gap-3 bg-transparent pl-[20px] pr-[152px]">
        <div className="flex min-w-0 items-center gap-[10px]">
          <h1 className="truncate text-[19px] font-bold leading-[24px] tracking-[-0.02em] text-ink-primary">
            系统设置
          </h1>
          {activeCategory === 'providers' && mockActive ? (
            <MockModeBadge compact />
          ) : null}
        </div>

        {onOpenCommandPalette ? (
          <div className="pointer-events-none hidden flex-1 items-center justify-center md:flex">
            <button
              type="button"
              onClick={onOpenCommandPalette}
              title="打开全局命令面板 (Ctrl+K)"
              className="pointer-events-auto inline-flex h-[34px] w-[256px] items-center justify-between rounded-full border border-[#E2E9F5] bg-white/85 px-[13px] text-[12px] font-medium text-[#64748B] shadow-[0_1px_4px_rgba(15,23,42,0.03)] backdrop-blur-sm transition-colors hover:border-[#BFD4F7] hover:bg-white hover:text-ink-primary dark:border-border-soft dark:bg-surface"
            >
              <span className="inline-flex items-center gap-[7px]">
                <Search className="h-[13.5px] w-[13.5px] shrink-0 text-[#94A3B8]" />
                <span>搜索设置项</span>
              </span>
              <kbd className="rounded-[6px] bg-[#F1F5F9] px-[6px] py-[1px] font-mono text-[10px] font-medium text-[#64748B] dark:bg-subtle dark:text-ink-muted">
                Ctrl+K
              </kbd>
            </button>
          </div>
        ) : null}

        <div className="flex shrink-0 items-center gap-[8px]">
          <button
            type="button"
            data-testid="settings-import-btn"
            title={
              canTransferSettings
                ? '从配置文件一键导入系统设置（自动保留本机音频设备）'
                : '配置导入仅在桌面客户端中可用'
            }
            disabled={
              !canTransferSettings ||
              !canCallApi ||
              !hasLoadedSettings ||
              loading ||
              saving ||
              exportingSettings ||
              pickingImportFile ||
              importingSettings
            }
            onClick={() => void handleStartImportSettings()}
            className="inline-flex h-[32px] items-center gap-1.5 whitespace-nowrap rounded-full border border-[#E2E9F5] bg-white px-[13px] text-[12px] font-medium leading-[18px] text-ink-primary shadow-[0_1px_3px_rgba(15,23,42,0.03)] transition-colors hover:bg-subtle disabled:cursor-not-allowed disabled:opacity-50 dark:border-border-soft dark:bg-surface"
          >
            {pickingImportFile ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
            <span>导入配置</span>
          </button>

          <button
            type="button"
            data-testid="settings-export-btn"
            title={
              canTransferSettings
                ? '导出当前系统设置（支持 AES-256-GCM 口令加密携带 API 密钥）'
                : '配置导出仅在桌面客户端中可用'
            }
            disabled={
              !canTransferSettings ||
              !canCallApi ||
              !hasLoadedSettings ||
              loading ||
              saving ||
              exportingSettings ||
              pickingImportFile ||
              importingSettings
            }
            onClick={() => {
              setExportError(null);
              setExportModalOpen(true);
            }}
            className="inline-flex h-[32px] items-center gap-1.5 whitespace-nowrap rounded-full border border-[#E2E9F5] bg-white px-[13px] text-[12px] font-medium leading-[18px] text-ink-primary shadow-[0_1px_3px_rgba(15,23,42,0.03)] transition-colors hover:bg-subtle disabled:cursor-not-allowed disabled:opacity-50 dark:border-border-soft dark:bg-surface"
          >
            <Lock className="h-[12px] w-[12px] shrink-0 text-[#475569] dark:text-ink-secondary" />
            <span>加密导出</span>
          </button>

          {activeCategory !== 'providers' || advancedMode ? (
            <button
              type="button"
              aria-busy={saving}
              disabled={!canCallApi || saving}
              onClick={() => void handleSaveNonSensitive()}
              className="xiaoqi-btn-primary inline-flex h-[32px] items-center gap-1.5 whitespace-nowrap rounded-full px-[15px] text-[12px] font-semibold leading-[18px] text-white transition-opacity hover:opacity-95 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
              <span>{saving ? '保存中…' : dirty ? '保存更改 *' : '保存更改'}</span>
            </button>
          ) : null}

          <button
            type="button"
            onClick={() => setTheme(resolvedTheme === 'dark' ? 'light' : 'dark')}
            aria-label={resolvedTheme === 'dark' ? '切换到浅色外观' : '切换到深色外观'}
            title={resolvedTheme === 'dark' ? '切换浅色外观' : '切换深色外观'}
            className="inline-flex h-[32px] w-[32px] shrink-0 items-center justify-center rounded-full border border-[#E2E9F5] bg-white text-ink-secondary shadow-[0_1px_3px_rgba(15,23,42,0.03)] transition-colors hover:bg-subtle hover:text-ink-primary dark:border-border-soft dark:bg-surface"
          >
            {resolvedTheme === 'dark' ? (
              <Sun className="h-[14px] w-[14px]" />
            ) : (
              <Moon className="h-[14px] w-[14px]" />
            )}
          </button>
        </div>
      </header>

      {/* Xiaoqi Screen 07 Split Body: Floating 206px Left Category Card + Right Config Canvas */}
      <div className="flex min-h-0 flex-1 flex-col gap-[16px] overflow-hidden bg-[#F4F7FC] px-[20px] pb-[16px] pt-[6px] md:flex-row dark:bg-canvas">
        <aside
          aria-label="设置分类导航"
          data-testid="settings-sidebar"
          className="flex w-full shrink-0 flex-col rounded-[14px] border border-[#E2E9F5] bg-surface p-[10px] shadow-[0_4px_14px_rgba(15,23,42,0.03)] md:h-full md:w-[206px] md:border-r md:border-[#E2E9F5] dark:border-hairline"
        >
          <nav className="flex flex-row gap-[4px] overflow-x-auto md:flex-1 md:flex-col md:overflow-y-auto">
            {SETTINGS_CATEGORIES.map((cat) => {
              const active = activeCategory === cat.id;
              const CatIcon = cat.icon;
              return (
                <button
                  key={cat.id}
                  type="button"
                  data-testid={`settings-nav-${cat.id}`}
                  aria-current={active ? 'page' : undefined}
                  onClick={() => setActiveCategory(cat.id)}
                  className={cn(
                    'flex shrink-0 items-center justify-between gap-2 rounded-[10px] border px-[11px] py-[9.5px] text-left transition-all',
                    active
                      ? 'border-[#D1E3FE] bg-[#EDF4FF] text-[#1D4ED8] shadow-[0_1px_4px_rgba(37,99,235,0.06)] dark:border-brand/40 dark:bg-brand-soft dark:text-brand-hover'
                      : 'border-transparent text-ink-primary hover:bg-[#F8FAFC] dark:hover:bg-subtle/70',
                  )}
                >
                  <div className="flex min-w-0 items-center gap-[9px]">
                    <CatIcon
                      className={cn(
                        'h-[15px] w-[15px] shrink-0',
                        active ? 'text-[#2563EB] dark:text-brand-hover' : 'text-ink-muted',
                      )}
                      aria-hidden="true"
                    />
                    <span
                      className={cn(
                        'whitespace-nowrap text-[13px] leading-[18px]',
                        active
                          ? 'font-bold text-[#1D4ED8] dark:text-brand-hover'
                          : 'font-semibold text-ink-primary',
                      )}
                    >
                      {cat.label}
                    </span>
                  </div>
                  {active ? (
                    <span
                      className="hidden h-[6px] w-[6px] shrink-0 rounded-full bg-[#2563EB] md:inline-block"
                      aria-hidden="true"
                    />
                  ) : null}
                  <span className="sr-only">{cat.shortDesc}</span>
                </button>
              );
            })}
          </nav>
        </aside>

        {/* Right Full-Width Workspace */}
        <section className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-transparent">
          {/* Scrollable Full-Width Settings Content */}
          <div className="flex flex-1 flex-col overflow-y-auto pr-[2px]">
            <div data-testid="settings-content-container" className="flex min-h-full w-full flex-col space-y-[14px] pb-1">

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

        {/* ================================================================ */}
        {/* TAB 1: 模型与服务商 (Figma Screen E Provider Hub + Advanced Mode) */}
        {/* ================================================================ */}
        {activeCategory === 'providers' ? (
          <div
            className="flex min-h-full flex-1 flex-col gap-[12px]"
            data-testid="settings-panel-providers"
          >
            {advancedMode ? (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-[12px] border border-hairline bg-surface px-[20px] py-[14px] shadow-card">
                <div>
                  <div className="text-[14px] font-bold text-ink-primary">
                    高级混搭模式
                  </div>
                  <p className="mt-0.5 text-[12px] text-ink-secondary">
                    可分别为语音识别、主备大模型与知识库向量化独立指定不同服务商
                  </p>
                </div>
                <button
                  type="button"
                  data-testid="settings-advanced-mode-toggle"
                  onClick={() => setAdvancedMode(false)}
                  aria-label="切换高级混搭模式"
                  className="inline-flex items-center gap-1.5 rounded-[8px] border border-border-soft bg-surface px-[12px] py-[6px] text-[12.5px] font-medium text-brand transition-colors hover:bg-brand-soft dark:text-brand-hover"
                >
                  <span>返回服务商聚合推荐</span>
                </button>
              </div>
            ) : null}

            {!advancedMode ? (
              /* ---------- Provider Hub Mode (Xiaoqi Screen 07 1:1 Fidelity) ---------- */
              <div
                className="flex min-h-full flex-1 flex-col gap-[14px]"
                data-testid="provider-hub-view"
              >
                {(() => {
                  const asrTestResult = connectivityResults[connectivityKey('asr')];
                  const volcConfigured =
                    settings.asr.provider === 'volcengine' && settings.asr.has_credentials;
                  const volcConnected =
                    volcConfigured &&
                    asrTestResult?.ok &&
                    asrTestResult.provider === 'volcengine';
                  const networkModeLabel =
                    settings.network.mode === 'auto'
                      ? '直连优先 (Auto)'
                      : settings.network.mode === 'direct'
                        ? '强制直连'
                        : settings.network.mode === 'system'
                          ? '系统代理'
                          : '自定义代理';

                  return (
                    <>
                      {/* Card 1: Volcengine Seed-ASR 2.0 Hero Card + 82x82 Tilted 12deg Crystal Acoustic Chip */}
                      <section
                        data-testid="provider-hub-volcengine"
                        className="relative overflow-hidden rounded-[16px] border-[1.3px] border-[#BDD6FB] bg-[linear-gradient(112deg,#E8F2FF_0%,#EEF4FE_52%,#E3ECFD_78%,#EAE8FE_100%)] px-[22px] pb-[16px] pt-[18px] shadow-[0_6px_22px_rgba(37,99,235,0.06)] dark:border-callout-border dark:bg-surface dark:bg-none"
                      >
                        {/* Studio-Grade Tilted 3D Crystal Acoustic Chip Stage (pure CSS/SVG, zero raster PNG, clear of buttons) */}
                        <div
                          className="pointer-events-none absolute right-[68px] top-[14px] z-0 hidden select-none md:block"
                          aria-hidden="true"
                        >
                          <div className="pointer-events-none absolute -inset-5 rounded-full bg-[radial-gradient(circle,rgba(59,130,246,0.28)_0%,rgba(99,102,241,0.10)_42%,rgba(59,130,246,0)_74%)]" />
                          <div className="pointer-events-none relative flex h-[82px] w-[82px] rotate-[12deg] items-center justify-center rounded-[20px] border-[1.5px] border-white/95 bg-[linear-gradient(145deg,rgba(255,255,255,0.92)_0%,rgba(235,244,255,0.82)_55%,rgba(214,230,255,0.72)_100%)] shadow-[0_14px_30px_-6px_rgba(37,99,235,0.24),0_4px_10px_rgba(59,130,246,0.12),inset_0_1.5px_2px_rgba(255,255,255,0.95),inset_0_-3px_6px_rgba(147,197,253,0.38)] backdrop-blur-md">
                            <div className="pointer-events-none absolute inset-[2px] rounded-[18px] bg-[linear-gradient(135deg,rgba(255,255,255,0.75)_0%,rgba(255,255,255,0)_48%)]" />
                            <svg
                              viewBox="0 0 46 44"
                              className="relative z-[1] h-[44px] w-[46px]"
                              aria-hidden="true"
                            >
                              <defs>
                                <linearGradient id="st-chip-wave" x1="0%" y1="0%" x2="0%" y2="100%">
                                  <stop offset="0%" stopColor="#1D4ED8" />
                                  <stop offset="100%" stopColor="#60A5FA" />
                                </linearGradient>
                              </defs>
                              <rect x="3" y="16" width="3.5" height="12" rx="1.75" fill="#93C5FD" />
                              <rect x="9.5" y="10" width="3.5" height="24" rx="1.75" fill="#60A5FA" />
                              <rect x="16" y="4" width="3.5" height="36" rx="1.75" fill="url(#st-chip-wave)" />
                              <rect x="22.5" y="8" width="3.5" height="28" rx="1.75" fill="#2563EB" />
                              <rect x="29" y="3" width="3.5" height="38" rx="1.75" fill="url(#st-chip-wave)" />
                              <rect x="35.5" y="12" width="3.5" height="20" rx="1.75" fill="#60A5FA" />
                              <rect x="42" y="17" width="3.5" height="10" rx="1.75" fill="#93C5FD" />
                            </svg>
                          </div>
                        </div>

                        {/* Top Badge Row + Corner Circular Arrow */}
                        <div className="relative z-[2] flex items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-[7px] pr-[96px]">
                            <span className="rounded-full bg-[#E0ECFE] px-[10px] py-[2.5px] text-[10.5px] font-bold leading-[15px] text-[#1D4ED8] dark:bg-brand-soft dark:text-brand-hover">
                              豆包 · 语音识别
                            </span>
                            <span className="rounded-full bg-[#EDE9FE] px-[10px] py-[2.5px] text-[10.5px] font-bold leading-[15px] text-[#6D28D9] dark:bg-purple-500/20 dark:text-purple-200">
                              主力推荐 · 极速流式
                            </span>
                            {volcConnected ? (
                              <span className="tabular-nums-strict inline-flex items-center gap-[5px] rounded-full bg-[#DCFCE7] px-[9px] py-[2.5px] text-[10.5px] font-bold leading-[15px] text-[#15803D] dark:bg-success-soft dark:text-status-success">
                                <span className="h-[6px] w-[6px] rounded-full bg-[#15803D] dark:bg-status-success" />
                                已连通 · {asrTestResult.latency_ms}ms
                              </span>
                            ) : volcConfigured ? (
                              <span className="inline-flex items-center gap-[5px] rounded-full bg-[#DCFCE7] px-[9px] py-[2.5px] text-[10.5px] font-bold leading-[15px] text-[#15803D] dark:bg-success-soft dark:text-status-success">
                                <span className="h-[6px] w-[6px] rounded-full bg-[#15803D] dark:bg-status-success" />
                                已配置
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-[5px] rounded-full bg-white/80 px-[9px] py-[2.5px] text-[10.5px] font-medium leading-[15px] text-[#64748B] dark:bg-subtle dark:text-ink-muted">
                                待配置
                              </span>
                            )}
                          </div>

                          <button
                            type="button"
                            onClick={() => setAdvancedMode(true)}
                            aria-label="展开语音识别高级参数"
                            title="切换高级混搭模式"
                            className="inline-flex h-[30px] w-[30px] shrink-0 items-center justify-center rounded-full border border-[#D4E2FA] bg-white/90 text-[#475569] shadow-[0_1px_4px_rgba(15,23,42,0.04)] transition-colors hover:border-brand hover:text-brand dark:border-border-soft dark:bg-canvas dark:text-ink-secondary"
                          >
                            <ArrowUpRight className="h-[14px] w-[14px]" />
                          </button>
                        </div>

                        {/* Title + 1-Line Subtitle */}
                        <div className="relative z-[2] mt-[8px] pr-[112px]">
                          <h2 className="text-[20px] font-bold leading-[27px] tracking-[-0.02em] text-[#0F172A] dark:text-ink-primary">
                            火山引擎 · 豆包 Seed-ASR 2.0
                          </h2>
                          <p className="mt-[2px] truncate text-[12px] leading-[17px] text-[#475569] dark:text-ink-secondary">
                            超低延迟全双工语音识别，支持中英混合与业务热词实时注入
                          </p>
                        </div>

                        {/* Single-Row Compact .asr-controls */}
                        <div className="relative z-[2] mt-[16px] flex flex-wrap items-center gap-[9px] lg:flex-nowrap">
                          <div className="relative flex h-[38px] min-w-[180px] flex-1 items-center gap-[6px] rounded-[10px] border border-[#CFE0FA] bg-white/95 pl-[12px] pr-[8px] shadow-[0_1px_3px_rgba(37,99,235,0.04)] transition-colors focus-within:border-brand dark:border-border-soft dark:bg-canvas">
                            <label
                              htmlFor="hub-volc-key"
                              className="absolute -top-[8px] left-[10px] rounded bg-[#EDF4FF] px-[5px] text-[10px] font-semibold leading-[14px] text-[#2563EB] dark:bg-surface dark:text-brand-hover"
                            >
                              API Key
                            </label>
                            <input
                              id="hub-volc-key"
                              type={showVolcKey ? 'text' : 'password'}
                              autoComplete="off"
                              data-testid="hub-volc-key-input"
                              value={hubVolcKey}
                              onChange={(e) => setHubVolcKey(e.target.value)}
                              placeholder={
                                volcConfigured
                                  ? 'ak-••••••••••••••••••••••••••••'
                                  : '粘贴豆包语音 API Key'
                              }
                              className="w-full min-w-0 bg-transparent text-[12.5px] text-ink-primary placeholder:text-ink-muted focus:outline-none"
                            />
                            <button
                              type="button"
                              onClick={() => setShowVolcKey((prev) => !prev)}
                              aria-label={showVolcKey ? '隐藏豆包 API Key' : '显示豆包 API Key'}
                              className="inline-flex h-[24px] w-[24px] shrink-0 items-center justify-center rounded-md text-[#64748B] transition-colors hover:bg-[#F1F5F9] hover:text-ink-primary dark:text-ink-muted dark:hover:bg-subtle"
                            >
                              {showVolcKey ? (
                                <EyeOff className="h-[13.5px] w-[13.5px]" />
                              ) : (
                                <Eye className="h-[13.5px] w-[13.5px]" />
                              )}
                            </button>
                          </div>

                          <button
                            type="button"
                            data-testid="hub-volc-test-btn"
                            aria-busy={
                              hubVolcApplying ||
                              Boolean(testingMap[connectivityKey('asr')]) ||
                              undefined
                            }
                            disabled={
                              !canCallApi ||
                              hubVolcApplying ||
                              Boolean(testingMap[connectivityKey('asr')])
                            }
                            onClick={() => void handleApplyVolcengineHub()}
                            className="inline-flex h-[38px] shrink-0 items-center gap-1.5 whitespace-nowrap rounded-[10px] border border-[#CFE0FA] bg-white px-[13px] text-[12px] font-semibold leading-[18px] text-[#1D4ED8] shadow-[0_1px_3px_rgba(37,99,235,0.04)] transition-colors hover:bg-[#EFF6FF] disabled:cursor-not-allowed disabled:opacity-50 dark:border-border-soft dark:bg-canvas dark:text-brand-hover"
                          >
                            {hubVolcApplying || testingMap[connectivityKey('asr')] ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin text-brand" />
                            ) : null}
                            <span>
                              {hubVolcApplying || testingMap[connectivityKey('asr')]
                                ? '测试中…'
                                : '测试连通'}
                            </span>
                          </button>

                          <select
                            id="hub-volc-engine"
                            data-testid="hub-volc-engine-select"
                            aria-label="豆包识别模型与精修模式"
                            value={
                              settings.asr.provider === 'volcengine' &&
                              VOLCENGINE_ASR_MODELS.some(
                                (m) => m.value === settings.asr.engine,
                              )
                                ? settings.asr.engine
                                : hubVolcEngine
                            }
                            onChange={(e) => {
                              setHubVolcEngine(e.target.value);
                              if (settings.asr.provider === 'volcengine') {
                                updateAsr({ engine: e.target.value });
                              }
                            }}
                            className="h-[38px] w-[176px] shrink-0 rounded-[10px] border border-[#CFE0FA] bg-white/95 px-[10px] text-[12px] font-medium text-ink-primary transition-colors focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 xl:w-[205px] dark:border-border-soft dark:bg-canvas"
                          >
                            {VOLCENGINE_ASR_MODELS.map((m) => (
                              <option key={m.value} value={m.value}>
                                {m.label}
                              </option>
                            ))}
                          </select>

                          <div className="flex h-[38px] shrink-0 items-center gap-[8px] rounded-[10px] border border-[#CFE0FA] bg-white/75 px-[11px] dark:border-border-soft dark:bg-canvas/80">
                            <Switch
                              data-testid="hub-hotwords-enabled-switch"
                              checked={settings.asr.hotwords_enabled !== false}
                              onCheckedChange={(checked) =>
                                updateAsr({ hotwords_enabled: checked })
                              }
                              aria-label="动态热词注入"
                            />
                            <span className="whitespace-nowrap text-[12px] font-semibold text-[#1E293B] dark:text-ink-primary">
                              动态热词注入
                            </span>
                          </div>
                        </div>

                        {/* Bottom Security Footnote (zero DPAPI/safeStorage wording inside providers panel) */}
                        <div className="relative z-[2] mt-[10px] flex items-center gap-[5px] text-[11px] font-medium leading-[15px] text-[#64748B] dark:text-ink-muted">
                          <Lock className="h-[11.5px] w-[11.5px] shrink-0 text-[#64748B] dark:text-ink-muted" />
                          <span>密钥由本机系统加密保护，永不明文落盘</span>
                        </div>
                      </section>

                      {/* Card 2 Container: Side-by-Side Equal-Height LLM & Embedding Cards + Pinned Footer Bar */}
                      <div
                        data-testid="provider-hub-dashscope"
                        className="flex flex-1 flex-col gap-[14px]"
                      >
                        <div className="grid grid-cols-1 gap-[14px] lg:grid-cols-2">
                          {/* Left Card: 语义解释大模型 LLM（严格隔离：不含 Embedding/向量） */}
                          <section className="flex min-h-[242px] flex-col justify-between gap-[12px] rounded-[14px] border border-[#E2E9F5] bg-surface p-[18px] shadow-[0_2px_10px_rgba(15,23,42,0.03)] dark:border-hairline">
                            <div>
                              <div className="flex items-center justify-between gap-2">
                                <h3 className="text-[15px] font-bold leading-[20px] text-ink-primary">
                                  语义解释大模型 LLM
                                </h3>
                                <button
                                  type="button"
                                  data-testid="settings-advanced-mode-toggle"
                                  aria-label="切换高级混搭模式"
                                  title="切换高级混搭模式"
                                  onClick={() => setAdvancedMode(true)}
                                  className="inline-flex h-[28px] w-[28px] shrink-0 items-center justify-center rounded-full border border-[#E2E9F5] bg-[#F8FAFC] text-[#475569] transition-colors hover:border-brand hover:text-brand dark:border-border-soft dark:bg-canvas dark:text-ink-secondary"
                                >
                                  <ArrowUpRight className="h-[13.5px] w-[13.5px]" />
                                </button>
                              </div>
                              <div className="mt-[4px] flex flex-wrap items-center justify-between gap-2">
                                <p className="text-[12px] leading-[17px] text-[#64748B] dark:text-ink-secondary">
                                  阿里云百炼（通义千问）
                                </p>
                                <HubServiceStatusPill
                                  testId="hub-service-status-llm"
                                  label="实时解释"
                                  testing={Boolean(testingMap[dashscopeLlmTestKey])}
                                  configured={Boolean(qwenProfile?.has_api_key)}
                                  result={connectivityResults[dashscopeLlmTestKey]}
                                  error={connectivityErrors[dashscopeLlmTestKey]}
                                />
                              </div>
                            </div>

                            <div className="space-y-[10px]">
                              <div>
                                <label
                                  htmlFor="hub-dashscope-llm-model"
                                  className="sr-only"
                                >
                                  实时解释与纪要模型
                                </label>
                                <select
                                  id="hub-dashscope-llm-model"
                                  data-testid="hub-dashscope-llm-model"
                                  value={hubLlmModel}
                                  onChange={(e) => setHubLlmModel(e.target.value)}
                                  className="h-[36px] w-full rounded-[10px] border border-[#DCE5F2] bg-white px-[12px] text-[12.5px] font-medium text-ink-primary transition-colors focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-border-soft dark:bg-canvas"
                                >
                                  {DASHSCOPE_LLM_MODELS.map((m) => (
                                    <option key={m.value} value={m.value}>
                                      {m.label}
                                    </option>
                                  ))}
                                </select>
                              </div>

                              <div className="flex items-center gap-[8px]">
                                <div className="flex h-[36px] min-w-0 flex-1 items-center gap-[6px] rounded-[10px] border border-[#DCE5F2] bg-white pl-[12px] pr-[8px] transition-colors focus-within:border-brand dark:border-border-soft dark:bg-canvas">
                                  <label htmlFor="hub-dashscope-key" className="sr-only">
                                    百炼统一 API Key
                                  </label>
                                  <input
                                    id="hub-dashscope-key"
                                    type={showDashscopeKey ? 'text' : 'password'}
                                    autoComplete="off"
                                    data-testid="hub-dashscope-key-input"
                                    value={hubDashscopeKey}
                                    onChange={(e) => setHubDashscopeKey(e.target.value)}
                                    placeholder={
                                      (settings.asr.provider === 'dashscope' &&
                                        settings.asr.has_credentials) ||
                                      Boolean(qwenProfile?.has_api_key)
                                        ? 'sk-••••••••••••••••••••'
                                        : '粘贴百炼 API Key（sk-...）'
                                    }
                                    className="w-full min-w-0 bg-transparent text-[12.5px] text-ink-primary placeholder:text-ink-muted focus:outline-none"
                                  />
                                  <button
                                    type="button"
                                    onClick={() => setShowDashscopeKey((prev) => !prev)}
                                    aria-label={
                                      showDashscopeKey ? '隐藏百炼 API Key' : '显示百炼 API Key'
                                    }
                                    className="inline-flex h-[24px] w-[24px] shrink-0 items-center justify-center rounded-md text-[#64748B] transition-colors hover:bg-[#F1F5F9] hover:text-ink-primary dark:text-ink-muted dark:hover:bg-subtle"
                                  >
                                    {showDashscopeKey ? (
                                      <EyeOff className="h-[13.5px] w-[13.5px]" />
                                    ) : (
                                      <Eye className="h-[13.5px] w-[13.5px]" />
                                    )}
                                  </button>
                                </div>

                                <button
                                  type="button"
                                  data-testid="hub-dashscope-apply-btn"
                                  disabled={!canCallApi || hubApplying}
                                  onClick={() => void handleApplyDashScopeHub()}
                                  className="inline-flex h-[36px] shrink-0 items-center gap-[5px] whitespace-nowrap rounded-[10px] border border-[#DCE5F2] bg-[#F8FAFC] px-[12px] text-[12px] font-semibold leading-[17px] text-[#1D4ED8] transition-colors hover:bg-[#EFF6FF] disabled:cursor-not-allowed disabled:opacity-50 dark:border-border-soft dark:bg-canvas dark:text-brand-hover"
                                >
                                  {hubApplying || testingMap[dashscopeLlmTestKey] ? (
                                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                  ) : null}
                                  <span>{hubApplying ? '测试中…' : '测试连通'}</span>
                                </button>
                              </div>
                            </div>

                            <p className="text-[11.5px] leading-[16px] text-[#64748B] dark:text-ink-muted">
                              支持 DeepSeek / OpenAI 兼容 / 本机 Ollama 混搭
                            </p>
                          </section>

                          {/* Right Card: 知识库向量化 Embedding（严格隔离：不含 LLM/大模型） */}
                          <section className="flex min-h-[242px] flex-col justify-between gap-[12px] rounded-[14px] border border-[#E2E9F5] bg-surface p-[18px] shadow-[0_2px_10px_rgba(15,23,42,0.03)] dark:border-hairline">
                            <div>
                              <div className="flex items-center justify-between gap-2">
                                <h3 className="text-[15px] font-bold leading-[20px] text-ink-primary">
                                  知识库向量化 Embedding
                                </h3>
                                <button
                                  type="button"
                                  aria-label="单独配置向量化服务商"
                                  title="切换高级混搭模式"
                                  onClick={() => setAdvancedMode(true)}
                                  className="inline-flex h-[28px] w-[28px] shrink-0 items-center justify-center rounded-full border border-[#E2E9F5] bg-[#F8FAFC] text-[#475569] transition-colors hover:border-brand hover:text-brand dark:border-border-soft dark:bg-canvas dark:text-ink-secondary"
                                >
                                  <ArrowUpRight className="h-[13.5px] w-[13.5px]" />
                                </button>
                              </div>
                              <div className="mt-[4px] flex flex-wrap items-center justify-between gap-2">
                                <p className="text-[12px] leading-[17px] text-[#64748B] dark:text-ink-secondary">
                                  阿里云百炼
                                </p>
                                <HubServiceStatusPill
                                  testId="hub-service-status-embedding"
                                  label="知识库向量"
                                  testing={Boolean(testingMap[connectivityKey('embedding')])}
                                  configured={
                                    settings.embedding.provider === 'qwen' &&
                                    settings.embedding.has_api_key
                                  }
                                  result={connectivityResults[connectivityKey('embedding')]}
                                  error={connectivityErrors[connectivityKey('embedding')]}
                                />
                              </div>
                            </div>

                            <div className="space-y-[10px]">
                              <div>
                                <label
                                  htmlFor="hub-dashscope-embed-model"
                                  className="sr-only"
                                >
                                  知识库向量化模型
                                </label>
                                <select
                                  id="hub-dashscope-embed-model"
                                  data-testid="hub-dashscope-embed-model"
                                  value={hubEmbedModel}
                                  onChange={(e) => setHubEmbedModel(e.target.value)}
                                  className="h-[36px] w-full rounded-[10px] border border-[#DCE5F2] bg-white px-[12px] text-[12.5px] font-medium text-ink-primary transition-colors focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-border-soft dark:bg-canvas"
                                >
                                  {DASHSCOPE_EMBED_MODELS.map((m) => (
                                    <option key={m.value} value={m.value}>
                                      {m.label}
                                    </option>
                                  ))}
                                </select>
                              </div>

                              <div className="flex h-[36px] items-center gap-[8px] rounded-[10px] border border-[#BBF7D0] bg-[#ECFDF5] px-[12px] text-[12px] font-semibold leading-[17px] text-[#15803D] dark:border-status-success/30 dark:bg-success-soft dark:text-status-success">
                                <CheckCircle2 className="h-[15px] w-[15px] shrink-0" />
                                <span className="truncate">本地 LanceDB + BM25 混合索引已就绪</span>
                              </div>
                            </div>

                            <p className="text-[11.5px] leading-[16px] text-[#64748B] dark:text-ink-muted">
                              知识库切块检索与引用溯源由本地索引直接加速
                            </p>
                          </section>
                        </div>

                        {/* Pinned Bottom Action Bar (.st-footer-bar — Screen 07 1:1 Fidelity) */}
                        <div className="mt-auto flex min-h-[54px] shrink-0 flex-wrap items-center justify-between gap-3 rounded-[12px] border border-[#DCE5F2] bg-surface px-[18px] py-[8px] shadow-[0_2px_8px_rgba(37,99,235,0.03)] dark:border-hairline">
                          <div className="flex items-center gap-[8px] text-[12px] font-medium text-[#334155] dark:text-ink-secondary">
                            <ShieldCheck className="h-[15px] w-[15px] shrink-0 text-[#2563EB] dark:text-brand-hover" />
                            <span>本机系统加密已激活 · 支持加密跨机迁移</span>
                          </div>
                          <div className="flex items-center gap-[8px]">
                            <button
                              type="button"
                              disabled={!canCallApi || loading}
                              onClick={() => {
                                setHubVolcKey('');
                                setHubDashscopeKey('');
                                if (apiClient) {
                                  void loadSettings(apiClient);
                                }
                                toast.info('已恢复为已保存配置');
                              }}
                              className="rounded-full border border-[#DCE5F2] bg-white px-[14px] py-[6px] text-[12px] font-medium text-[#475569] transition-colors hover:bg-subtle hover:text-ink-primary disabled:opacity-50 dark:border-border-soft dark:bg-canvas dark:text-ink-secondary"
                            >
                              恢复默认
                            </button>
                            <button
                              type="button"
                              aria-busy={saving}
                              disabled={!canCallApi || saving}
                              onClick={() => void handleSaveNonSensitive()}
                              className="xiaoqi-btn-primary rounded-full px-[17px] py-[6px] text-[12px] font-semibold text-white transition-opacity hover:opacity-95 disabled:opacity-50"
                            >
                              {saving ? '保存中…' : '保存设置'}
                              <span className="sr-only"> 保存更改</span>
                            </button>
                          </div>
                        </div>

                        {/* Collapsed Secondary Disclosure: Backup ASR, Runtime Indicators & Quick Presets (preserved for Vitest & power users) */}
                        <details className="rounded-[10px] border border-transparent px-[4px] py-[2px] text-[11px] text-ink-muted open:border-[#DCE5F2] open:bg-white/75 open:px-[14px] open:py-[8px] dark:open:border-hairline dark:open:bg-surface/80">
                          <summary className="cursor-pointer select-none font-medium text-ink-secondary hover:text-ink-primary">
                            备选 ASR 引擎、能力状态与快速预设方案
                          </summary>
                          <div className="mt-2.5 space-y-2.5 border-t border-hairline pt-2.5">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div className="flex flex-wrap items-center gap-2">
                                <label
                                  htmlFor="hub-dashscope-asr-model"
                                  className="text-[12px] font-medium text-ink-secondary"
                                >
                                  双云互备 ASR：
                                </label>
                                <select
                                  id="hub-dashscope-asr-model"
                                  data-testid="hub-dashscope-asr-model"
                                  value={hubAsrModel}
                                  onChange={(e) => setHubAsrModel(e.target.value)}
                                  className="h-[32px] rounded-[8px] border border-border-soft bg-canvas px-[10px] text-[12px] text-ink-primary focus:border-brand focus:outline-none"
                                >
                                  {DASHSCOPE_ASR_MODELS.map((m) => (
                                    <option key={m.value} value={m.value}>
                                      {m.label}
                                    </option>
                                  ))}
                                </select>
                                <HubServiceStatusPill
                                  testId="hub-service-status-asr"
                                  label="备用语音识别"
                                  testing={Boolean(testingMap[connectivityKey('asr')])}
                                  configured={
                                    settings.asr.provider === 'dashscope' &&
                                    settings.asr.has_credentials
                                  }
                                  result={connectivityResults[connectivityKey('asr')]}
                                  error={connectivityErrors[connectivityKey('asr')]}
                                />
                              </div>
                              <button
                                type="button"
                                onClick={() => setActiveCategory('appearance')}
                                className="shrink-0 text-[12px] font-medium text-brand hover:opacity-80 dark:text-brand-hover"
                              >
                                管理全局快捷键 →
                              </button>
                            </div>

                            <div className="flex flex-wrap items-center gap-x-[16px] gap-y-1 text-[12px] text-ink-secondary">
                              <span>
                                本地 CAM++ 声纹分离：
                                {settings.audio.remote_diarization_enabled !== false
                                  ? '已就绪'
                                  : '已关闭'}
                              </span>
                              <span>网络策略：{networkModeLabel}</span>
                              <span>悬浮窗共享隐身：默认开启</span>
                            </div>

                            <div className="flex flex-wrap items-center gap-[8px]">
                              <span className="text-[11.5px] text-ink-muted">快速预设方案：</span>
                              <button
                                type="button"
                                data-testid="provider-preset-volcengine"
                                onClick={() => void handleApplyVolcengineAsrPreset()}
                                className="rounded-[7px] border border-callout-border bg-callout px-[10px] py-[4px] text-[11.5px] font-medium text-brand hover:bg-brand-soft dark:text-brand-hover"
                              >
                                切换至豆包流式 ASR
                              </button>
                              <button
                                type="button"
                                data-testid="provider-preset-tencent-deepseek"
                                onClick={() => void handleApplyTencentDeepSeekPreset()}
                                className="rounded-[7px] border border-hairline bg-canvas px-[10px] py-[4px] text-[11.5px] font-medium text-ink-secondary hover:border-border-soft hover:text-ink-primary"
                              >
                                腾讯云 + DeepSeek
                              </button>
                              <button
                                type="button"
                                data-testid="provider-preset-ollama"
                                onClick={() => void handleApplyOllamaPreset()}
                                className="rounded-[7px] border border-hairline bg-canvas px-[10px] py-[4px] text-[11.5px] font-medium text-ink-secondary hover:border-border-soft hover:text-ink-primary"
                              >
                                Ollama 本地离线
                              </button>
                              {!isProduction ? (
                                <button
                                  type="button"
                                  data-testid="provider-preset-mock"
                                  onClick={() => void handleApplyMockPreset()}
                                  className="inline-flex items-center gap-1 rounded-[7px] border border-hairline bg-canvas px-[10px] py-[4px] text-[11.5px] font-medium text-ink-secondary hover:border-border-soft hover:text-ink-primary"
                                >
                                  <FlaskConical className="h-3 w-3 text-status-warning" />
                                  <span>启用演示模式</span>
                                </button>
                              ) : null}
                            </div>
                          </div>
                        </details>
                      </div>
                    </>
                  );
                })()}
              </div>
            ) : (
              /* ---------- Advanced Mix-and-Match Mode ---------- */
              <div className="space-y-5" data-testid="provider-advanced-view">
                {/* Advanced 1: ASR */}
                <section className="rounded-xl border border-hairline bg-surface p-5 shadow-soft">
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
                <section className="rounded-xl border border-hairline bg-surface p-5 shadow-soft">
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
                <section className="rounded-xl border border-hairline bg-surface p-5 shadow-soft">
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

            {/* Xiaoqi Screen 07 Footer Action Bar for Advanced Mode (Hub mode shows above-the-fold footer bar) */}
            {advancedMode ? (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-[14px] border border-[#E2E9F5] bg-surface px-[20px] py-[12px] shadow-[0_2px_8px_rgba(37,99,235,0.03)] dark:border-hairline">
                <span className="text-[12px] text-ink-muted">
                  密钥仅在本机安全存储保护，支持按场景随时切换主力模型与备用线路。
                </span>
                <div className="flex items-center gap-[8px]">
                  <button
                    type="button"
                    disabled={!canCallApi || loading}
                    onClick={() => {
                      setHubVolcKey('');
                      setHubDashscopeKey('');
                      if (apiClient) {
                        void loadSettings(apiClient);
                      }
                      toast.info('已恢复为已保存配置');
                    }}
                    className="rounded-full border border-[#DCE5F2] bg-surface px-[14px] py-[6px] text-[12.5px] font-medium text-ink-secondary transition-colors hover:bg-subtle hover:text-ink-primary disabled:opacity-50 dark:border-border-soft"
                  >
                    恢复默认
                  </button>
                  <button
                    type="button"
                    aria-busy={saving}
                    disabled={!canCallApi || saving}
                    onClick={() => void handleSaveNonSensitive()}
                    className="xiaoqi-btn-primary rounded-full px-[16px] py-[6px] text-[12.5px] font-semibold text-white transition-opacity hover:opacity-95 disabled:opacity-50"
                  >
                    {saving ? '保存中…' : '保存设置'}
                  </button>
                </div>
              </div>
            ) : null}
          </div>
        ) : null}

        {activeCategory === 'network' ? <NetworkSettingsPanel /> : null}

        {/* ================================================================ */}
        {/* TAB 2: 音频与采集 (Figma Screen J Panel 2)                         */}
        {/* ================================================================ */}
        {activeCategory === 'audio' ? (
          <section
            data-testid="settings-panel-audio"
            className="rounded-[12px] border border-hairline bg-surface px-[24px] py-[22px] shadow-card"
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-[10px]">
                <h2 className="text-[15.5px] font-bold leading-[22px] text-ink-primary">
                  双路 WASAPI 采集与本地 CAM++ 声纹库
                </h2>
                {audioDevices?.is_mock ? (
                  <MockModeBadge compact label="模拟音频设备" />
                ) : (
                  <span className="rounded-[5px] bg-success-soft px-[9px] py-[2px] text-[11px] font-medium leading-[16px] text-status-success">
                    16kHz / 40ms PCM 正常
                  </span>
                )}
              </div>

              <button
                type="button"
                data-testid="refresh-audio-devices-btn"
                disabled={!canCallApi || loadingAudioDevices}
                onClick={() => void handleRefreshAudioDevices()}
                className="inline-flex items-center gap-1.5 rounded-[8px] border border-border-soft bg-surface px-[12px] py-[6px] text-[12.5px] font-medium leading-[18px] text-ink-primary transition-colors hover:bg-subtle disabled:cursor-not-allowed disabled:opacity-50"
              >
                <RefreshCw
                  className={cn('h-3.5 w-3.5', loadingAudioDevices && 'animate-spin')}
                />
                <span>刷新设备</span>
              </button>
            </div>

            <p className="mt-1.5 text-[12px] leading-[18px] text-ink-secondary">
              系统扬声器回采（Loopback）固定识别为「他人」，麦克风固定识别为「我」。所有音频流仅在内存中实时处理，默认不落盘留存原始录音。
            </p>

            {audioDevices?.is_mock ? (
              <div
                data-testid="mock-audio-devices-notice"
                className="mt-3 flex items-center gap-2 rounded-[8px] border border-status-warning/30 bg-status-warning/10 px-3 py-2 text-xs text-amber-800 dark:text-amber-200"
              >
                <AlertTriangle className="h-4 w-4 shrink-0 text-status-warning" />
                <span>
                  当前音频采集处于模拟设备列表（{audioDevices.backend}
                  ），未检测到真实系统音频硬件；您仍可在实时会议页通过「导入录音」或模拟会议进行演练。
                </span>
              </div>
            ) : null}

            {audioDevicesError ? (
              <div className="mt-3 flex items-center gap-2 rounded-[8px] border border-status-danger/30 bg-danger-soft px-3 py-2 text-xs text-rose-700 dark:text-rose-300">
                <XCircle className="h-4 w-4 shrink-0 text-status-danger" />
                <span>获取音频设备列表失败：{audioDevicesError}</span>
              </div>
            ) : null}

            <div className="mt-[16px] grid grid-cols-1 gap-[14px] md:grid-cols-2">
              <div>
                <label
                  htmlFor="audio-output-device"
                  className="block text-[12px] font-medium leading-[17px] text-ink-secondary"
                >
                  系统输出设备（他人 · Loopback）
                </label>
                <select
                  id="audio-output-device"
                  value={settings.audio.output_device_id}
                  onChange={(e) => updateAudio({ output_device_id: e.target.value })}
                  className="mt-[6px] h-[38px] w-full rounded-[8px] border border-hairline bg-canvas px-[12px] text-[13px] text-ink-primary transition-colors focus:border-brand focus:bg-surface focus:outline-none focus:ring-2 focus:ring-brand/20"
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
                      {device.sample_rate
                        ? ` (${device.sample_rate}Hz / ${device.channels}ch)`
                        : ''}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label
                  htmlFor="audio-input-device"
                  className="block text-[12px] font-medium leading-[17px] text-ink-secondary"
                >
                  麦克风输入设备（我 · Mic）
                </label>
                <select
                  id="audio-input-device"
                  value={settings.audio.input_device_id}
                  onChange={(e) => updateAudio({ input_device_id: e.target.value })}
                  className="mt-[6px] h-[38px] w-full rounded-[8px] border border-hairline bg-canvas px-[12px] text-[13px] text-ink-primary transition-colors focus:border-brand focus:bg-surface focus:outline-none focus:ring-2 focus:ring-brand/20"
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
                      {device.sample_rate
                        ? ` (${device.sample_rate}Hz / ${device.channels}ch)`
                        : ''}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="mt-[16px] flex items-center justify-between gap-3 rounded-[8px] bg-canvas px-[16px] py-[12px]">
              <div>
                <div className="text-[13px] font-semibold text-ink-primary">
                  默认开启麦克风采集
                </div>
                <p className="mt-0.5 text-[11.5px] text-ink-secondary">
                  关闭后仅采集参会他人的扬声器声音（会中也可在顶部控制条随时开关）
                </p>
              </div>
              <Switch
                data-testid="settings-mic-enabled-switch"
                checked={settings.audio.mic_enabled}
                onCheckedChange={(checked) => updateAudio({ mic_enabled: checked })}
                aria-label="启用麦克风采集通道"
              />
            </div>

            <div className="mt-[16px] space-y-4 border-t border-hairline pt-[16px]">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <div className="text-[13.5px] font-bold text-ink-primary">
                    本地持久声纹库（跨会议实名认人 · 零录音落盘）
                  </div>
                  <p className="mt-0.5 text-[11.5px] text-ink-secondary">
                    开启 CAM++ 后仅在内存中保留最近 45 秒音频用于声纹切分，SQLite 仅保存 192 维不可逆归一化特征向量。
                  </p>
                </div>
                <div className="flex shrink-0 items-center gap-3">
                  <button
                    type="button"
                    data-testid="refresh-voiceprints-btn"
                    disabled={!canCallApi || voiceprintLoading}
                    onClick={() => void loadVoiceprintSpeakers()}
                    aria-label="刷新声纹库"
                    className="inline-flex h-7 w-7 items-center justify-center rounded-[6px] border border-hairline bg-surface text-ink-muted transition-colors hover:bg-subtle hover:text-ink-primary disabled:opacity-40"
                  >
                    <RefreshCw
                      className={cn(
                        'h-3.5 w-3.5',
                        voiceprintLoading && 'animate-spin',
                      )}
                    />
                  </button>
                  <button
                    type="button"
                    data-testid="clear-all-voiceprints-btn"
                    disabled={!canCallApi || voiceprintSpeakers.length === 0}
                    onClick={() => {
                      if (!apiClient) {
                        return;
                      }
                      void apiClient
                        .clearAllSpeakerVoiceprints()
                        .then((res) => {
                          toast.success(
                            `已清空 ${res.cleared_count} 个本地声纹档案`,
                          );
                          void loadVoiceprintSpeakers();
                        })
                        .catch((err) =>
                          toast.error(
                            err instanceof Error ? err.message : String(err),
                          ),
                        );
                    }}
                    className="text-[12px] font-medium text-status-danger transition-opacity hover:opacity-80 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    清空全部声纹
                  </button>
                  <Switch
                    data-testid="settings-remote-diarization-switch"
                    checked={settings.audio.remote_diarization_enabled !== false}
                    onCheckedChange={(checked) =>
                      updateAudio({ remote_diarization_enabled: checked })
                    }
                    aria-label="启用远端多人声纹分离"
                  />
                </div>
              </div>

              {voiceprintError ? (
                <p className="text-[11.5px] text-rose-600 dark:text-rose-300">
                  {voiceprintError}
                </p>
              ) : null}

              <div className="space-y-[8px]" data-testid="voiceprint-speaker-list">
                {voiceprintSpeakers.length === 0 ? (
                  <p className="rounded-[8px] bg-canvas px-[14px] py-[11px] text-[12px] text-ink-muted">
                    暂无已记忆的跨会议声纹角色。将「他人 1」改名为真实姓名后会自动升级为跨会议角色。
                  </p>
                ) : (
                  voiceprintSpeakers.map((speaker) => (
                    <div
                      key={speaker.id}
                      data-testid={`voiceprint-speaker-${speaker.id}`}
                      className="flex items-center justify-between gap-3 rounded-[8px] bg-canvas px-[14px] py-[10px]"
                    >
                      <div className="flex min-w-0 items-center gap-[8px]">
                        <span
                          className="h-[7px] w-[7px] shrink-0 rounded-full"
                          style={{ backgroundColor: speaker.color || '#14B8A6' }}
                          aria-hidden="true"
                        />
                        <span className="truncate text-[13px] font-semibold text-ink-primary">
                          {speaker.name}
                        </span>
                        <span className="tabular-nums-strict truncate text-[11.5px] text-ink-muted">
                          {(speaker.sample_duration_ms ?? 0) / 1000 > 0
                            ? `已采集 ${Math.round((speaker.sample_duration_ms ?? 0) / 1000)}s · 192 维特征`
                            : '192 维特征 · 已记忆'}
                        </span>
                      </div>
                      <button
                        type="button"
                        aria-label={`删除 ${speaker.name} 的声纹`}
                        data-testid={`delete-voiceprint-${speaker.id}`}
                        disabled={!apiClient}
                        onClick={() => {
                          if (!apiClient) {
                            return;
                          }
                          void apiClient
                            .clearSpeakerVoiceprint(speaker.id)
                            .then(() => {
                              toast.success(`已删除「${speaker.name}」的声纹`);
                              void loadVoiceprintSpeakers();
                            })
                            .catch((err) =>
                              toast.error(
                                err instanceof Error ? err.message : String(err),
                              ),
                            );
                        }}
                        className="shrink-0 text-[12px] font-medium text-ink-muted transition-colors hover:text-status-danger disabled:opacity-40"
                      >
                        移除
                      </button>
                    </div>
                  ))
                )}
              </div>

              <div className="grid grid-cols-1 gap-4 border-t border-hairline pt-[14px] md:grid-cols-2">
                <div className="space-y-2">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-medium text-ink-primary">声纹匹配灵敏度</span>
                    <span className="tabular-nums-strict rounded-md bg-canvas px-2 py-0.5 font-mono font-semibold text-brand dark:text-brand-hover">
                      {Number(
                        settings.audio.diarization_match_threshold ?? 0.54,
                      ).toFixed(2)}
                    </span>
                  </div>
                  <Slider
                    aria-label="声纹匹配阈值"
                    min={0.4}
                    max={0.75}
                    step={0.01}
                    value={[
                      Number(settings.audio.diarization_match_threshold ?? 0.54),
                    ]}
                    onValueChange={([value]) =>
                      updateAudio({
                        diarization_match_threshold: Number(value.toFixed(2)),
                      })
                    }
                  />
                  <p className="text-[11px] text-ink-muted">
                    数值越高越不易误认，但新角色更容易被拆分；默认 0.54。
                  </p>
                </div>

                <div className="space-y-2">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-medium text-ink-primary">ASR 断句静音时长</span>
                    <span className="tabular-nums-strict rounded-md bg-canvas px-2 py-0.5 font-mono font-semibold text-brand dark:text-brand-hover">
                      {Number(
                        settings.audio.asr_max_sentence_silence_ms ?? 500,
                      )}{' '}
                      ms
                    </span>
                  </div>
                  <Slider
                    aria-label="ASR 断句静音时长"
                    min={250}
                    max={1200}
                    step={50}
                    value={[
                      Number(settings.audio.asr_max_sentence_silence_ms ?? 500),
                    ]}
                    onValueChange={([value]) =>
                      updateAudio({
                        asr_max_sentence_silence_ms: Math.round(value),
                      })
                    }
                  />
                  <p className="text-[11px] text-ink-muted">
                    越短越容易在多人接话处断开；默认 500ms（仅对阿里云百炼实时 ASR 生效）。
                  </p>
                </div>
              </div>
            </div>
          </section>
        ) : null}

        {/* ================================================================ */}
        {/* TAB 3: 解释与分段                                                 */}
        {/* ================================================================ */}
        {activeCategory === 'explain' ? (
          <section
            data-testid="settings-panel-explain"
            className="space-y-5 rounded-xl border border-hairline bg-surface p-5 shadow-soft"
          >
            <div>
              <h2 className="text-[15px] font-semibold text-ink-primary">
                默认解释详略档位
              </h2>
              <p className="mt-1 text-xs text-ink-secondary">
                会中可随时在「人话解释」面板顶栏一键切换
              </p>
              <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
                {VERBOSITY_CARDS.map((card) => {
                  const selected = settings.explain.verbosity === card.value;
                  return (
                    <button
                      key={card.value}
                      type="button"
                      data-testid={`settings-verbosity-${card.value}`}
                      onClick={() => updateExplain({ verbosity: card.value })}
                      className={cn(
                        'rounded-xl border p-3.5 text-left transition-all',
                        selected
                          ? 'border-brand bg-brand-soft/60 ring-1 ring-brand/30'
                          : 'border-hairline bg-surface hover:border-border-soft hover:bg-subtle/40',
                      )}
                    >
                      <div className="text-sm font-semibold text-ink-primary">
                        {card.title}
                      </div>
                      <p className="mt-1 text-xs leading-relaxed text-ink-secondary">
                        {card.desc}
                      </p>
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="flex items-center justify-between gap-3 rounded-xl border border-hairline bg-brand-soft/40 px-4 py-3">
              <div>
                <div className="text-sm font-medium text-ink-primary">
                  自动生成人话解释
                </div>
                <p className="text-xs text-ink-secondary">
                  默认关闭。开启后将按停顿、字数、说话人切换等规则自动流式解释；关闭时仅在点击「立即解释」或按 Alt+Shift+E 时解读新增发言（不影响实时转写与录音暂停/继续）
                </p>
              </div>
              <Switch
                data-testid="settings-auto-explain-switch"
                checked={Boolean(settings.explain.auto_explain)}
                onCheckedChange={(checked) => updateExplain({ auto_explain: checked })}
                aria-label="自动生成人话解释"
              />
            </div>

            <div className="flex items-center justify-between gap-3 rounded-xl bg-subtle/50 px-4 py-3">
              <div>
                <div className="text-sm font-medium text-ink-primary">
                  同时解释「我（麦克风）」的发言
                </div>
                <p className="text-xs text-ink-secondary">
                  默认仅对参会他人发言生成人话解读，开启后也会对自己的发言触发解释
                </p>
              </div>
              <Switch
                data-testid="settings-explain-self-switch"
                checked={settings.explain.explain_self}
                onCheckedChange={(checked) => updateExplain({ explain_self: checked })}
                aria-label="同时解释我的发言"
              />
            </div>

            {/* Sliders for semantic segmentation thresholds */}
            <div className="space-y-4 border-t border-hairline pt-4">
              <h3 className="text-sm font-semibold text-ink-primary">
                语义分段触发阈值
              </h3>

              <div className="space-y-2">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-medium text-ink-primary">
                    发言停顿切分阈值
                  </span>
                  <span className="tabular-nums-strict rounded-md bg-subtle px-2 py-0.5 font-mono font-semibold text-brand dark:text-brand-hover">
                    {settings.explain.pause_seconds.toFixed(1)} 秒
                  </span>
                </div>
                <Slider
                  aria-label="停顿切分阈值"
                  min={0.5}
                  max={10}
                  step={0.5}
                  value={[settings.explain.pause_seconds]}
                  onValueChange={([val]) =>
                    updateExplain({ pause_seconds: Number(val.toFixed(1)) })
                  }
                />
              </div>

              <div className="space-y-2">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-medium text-ink-primary">
                    单段最大累计字数
                  </span>
                  <span className="tabular-nums-strict rounded-md bg-subtle px-2 py-0.5 font-mono font-semibold text-brand dark:text-brand-hover">
                    {settings.explain.max_chars} 字
                  </span>
                </div>
                <Slider
                  aria-label="单段最大累计字数"
                  min={30}
                  max={1000}
                  step={10}
                  value={[settings.explain.max_chars]}
                  onValueChange={([val]) => updateExplain({ max_chars: Math.round(val) })}
                />
              </div>

              <div className="space-y-2">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-medium text-ink-primary">
                    单段最长累计时长
                  </span>
                  <span className="tabular-nums-strict rounded-md bg-subtle px-2 py-0.5 font-mono font-semibold text-brand dark:text-brand-hover">
                    {settings.explain.max_seconds} 秒
                  </span>
                </div>
                <Slider
                  aria-label="单段最长累计时长"
                  min={10}
                  max={300}
                  step={5}
                  value={[settings.explain.max_seconds]}
                  onValueChange={([val]) =>
                    updateExplain({ max_seconds: Math.round(val) })
                  }
                />
              </div>
            </div>
          </section>
        ) : null}

        {/* ================================================================ */}
        {/* TAB 4: 外观与快捷键 (Figma Screen J Panels 3 & 4)                  */}
        {/* ================================================================ */}
        {activeCategory === 'appearance' ? (
          <div
            data-testid="settings-panel-appearance"
            className="space-y-[18px]"
          >
            <section className="rounded-[12px] border border-hairline bg-surface px-[24px] py-[22px] shadow-card">
              <h2 className="text-[15.5px] font-bold leading-[22px] text-ink-primary">
                外观主题与窗口防误退策略
              </h2>
              <p className="mt-1 text-[12px] text-ink-secondary">
                主题偏好实时同步至主窗口与置顶悬浮窗
              </p>

              {/* Screen J Panel 3 Horizontal Theme Swatch Cards */}
              <div className="mt-[16px] grid grid-cols-1 gap-[12px] sm:grid-cols-3">
                {THEME_CARDS.map((card) => {
                  const active = theme === card.value;
                  const swatchBg =
                    card.value === 'light'
                      ? 'bg-[#F5F6F8] border-[#E5E6EB]'
                      : card.value === 'dark'
                        ? 'bg-[#1C1F26] border-[#2E323D]'
                        : 'bg-gradient-to-br from-[#F5F6F8] via-[#DFE3EA] to-[#1C1F26] border-[#C9CDD4]';
                  return (
                    <button
                      key={card.value}
                      type="button"
                      data-testid={`settings-theme-${card.value}`}
                      aria-pressed={active}
                      onClick={() => setTheme(card.value)}
                      className={cn(
                        'flex items-center gap-[12px] rounded-[10px] border px-[14px] py-[13px] text-left transition-all',
                        active
                          ? 'border-[1.5px] border-brand bg-callout'
                          : 'border-hairline bg-canvas hover:border-border-soft',
                      )}
                    >
                      <span
                        className={cn(
                          'h-[26px] w-[26px] shrink-0 rounded-[6px] border',
                          swatchBg,
                        )}
                        aria-hidden="true"
                      />
                      <div className="min-w-0">
                        <div
                          className={cn(
                            'text-[13px] font-bold leading-[18px]',
                            active
                              ? 'text-brand dark:text-brand-hover'
                              : 'text-ink-primary',
                          )}
                        >
                          {card.label}
                        </div>
                        <p className="mt-0.5 truncate text-[11.5px] leading-[16px] text-ink-secondary">
                          {card.desc}
                        </p>
                      </div>
                    </button>
                  );
                })}
              </div>

              <div className="mt-[14px] flex items-center justify-between gap-3 rounded-[8px] bg-canvas px-[16px] py-[12px]">
                <div>
                  <div className="text-[13px] font-semibold text-ink-primary">
                    收起左侧主导航栏
                  </div>
                  <p className="mt-0.5 text-[11.5px] text-ink-secondary">
                    将左侧栏折叠为紧凑图标栏，为实时会议三栏工作区留出更宽视野
                  </p>
                </div>
                <Switch
                  data-testid="settings-sidebar-collapse-switch"
                  checked={sidebarCollapsed}
                  onCheckedChange={setSidebarCollapsed}
                  aria-label="收起左侧主导航栏"
                />
              </div>
            </section>

            <GlobalShortcutsCard />

            <section className="rounded-[12px] border border-hairline bg-surface px-[24px] py-[20px] shadow-card">
              <div className="flex items-center gap-2">
                <Keyboard className="h-4 w-4 text-brand dark:text-brand-hover" />
                <h2 className="text-[14.5px] font-bold text-ink-primary">
                  应用内快捷键速查
                </h2>
              </div>

              <div className="mt-3 divide-y divide-hairline">
                {KEYBOARD_SHORTCUTS.map((sc) => (
                  <div
                    key={sc.action}
                    className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-xs"
                  >
                    <div>
                      <span className="font-medium text-ink-primary">
                        {sc.action}
                      </span>
                      <Badge variant="default" size="sm" className="ml-2">
                        {sc.scope}
                      </Badge>
                    </div>
                    <div className="flex items-center gap-1">
                      {sc.keys.map((k) => (
                        <kbd
                          key={k}
                          className="rounded-[6px] border border-border-soft bg-canvas px-2 py-0.5 font-mono text-[11px] font-medium text-ink-primary"
                        >
                          {k}
                        </kbd>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </div>
        ) : null}

        {/* ================================================================ */}
        {/* TAB 5: 系统诊断与安全 (Technical details live ONLY here)           */}
        {/* ================================================================ */}
        {activeCategory === 'diagnostics' ? (
          <div
            data-testid="settings-panel-diagnostics"
            className="space-y-5"
          >
            {/* M21-FE-007：数据发送范围（按当前服务配置） */}
            <section
              data-testid="settings-data-send-scope"
              className="rounded-xl border border-hairline bg-surface p-5 shadow-soft"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <ShieldCheck className="h-4 w-4 text-brand dark:text-brand-hover" />
                  <h2 className="text-[15px] font-semibold text-ink-primary">
                    数据发送范围（按当前服务配置）
                  </h2>
                </div>
                <Badge variant="default" size="sm" shape="pill">
                  当前服务配置：{serviceConfigurationKindLabel(classifyServiceConfiguration(settings))}
                </Badge>
              </div>
              <p className="mt-2 text-xs leading-relaxed text-ink-secondary">
                本清单按「模型与服务商」当前配置生成。本地保存不等于本地处理：转写记录、纪要与知识库文件保存在本机，但下列内容会按当前配置发送至对应目标；修改服务商或 Base URL 后，目标会随之变化。
              </p>
              <div className="mt-3 space-y-2">
                <DataSendTargetSummaryList settings={settings} testIdPrefix="settings-target" />
                <DataSendScopeList settings={settings} mode="all" testIdPrefix="settings-send-scope" />
              </div>
              <p className="mt-2 text-[11px] leading-relaxed text-ink-muted">
                热词只发送术语 / 标题级词条且不发送文档正文；文档分块、证据等其它链路仍会发送正文，不能把热词边界扩大为所有链路都不发正文。
              </p>
            </section>

            {/* Encryption & Security Card */}
            <section className="rounded-xl border border-hairline bg-surface p-5 shadow-soft">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <ShieldCheck className="h-4 w-4 text-status-success" />
                  <h2 className="text-[15px] font-semibold text-ink-primary">
                    本机密钥安全存储
                  </h2>
                </div>
                <Badge
                  variant={encryptionEnabled ? 'success' : 'warning'}
                  size="sm"
                  shape="pill"
                >
                  {encryptionEnabled
                    ? 'Windows DPAPI / safeStorage 加密就绪'
                    : '安全存储未就绪（只读）'}
                </Badge>
              </div>

              <p className="mt-2 text-xs leading-relaxed text-ink-secondary">
                所有 API Key 与 SecretKey 均经 Electron{' '}
                <code className="rounded bg-subtle px-1 py-0.5 font-mono text-[11px]">
                  safeStorage
                </code>
                （Windows DPAPI）加密保存于本机，渲染进程与本地数据库均不留存明文密钥。
              </p>

              <dl className="mt-4 space-y-2 border-t border-hairline pt-3 text-xs">
                <div className="flex items-center justify-between gap-4">
                  <dt className="text-ink-muted">本地数据目录</dt>
                  <dd className="truncate font-mono text-[11px] text-ink-primary">
                    {appStatus?.dataDir || '—'}
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-4">
                  <dt className="text-ink-muted">已加密配置项</dt>
                  <dd className="tabular-nums-strict text-ink-primary">
                    ASR：{settings.asr.has_credentials ? '已配置' : '未配置'} · LLM：
                    {settings.llm.profiles.filter((p) => p.has_api_key).length} 个 ·
                    Embedding：{settings.embedding.has_api_key ? '已配置' : '未配置'}
                  </dd>
                </div>
              </dl>

              <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-hairline pt-4">
                <span className="text-xs text-ink-secondary">
                  如需交接设备或重置凭证，可一键清空本机保存的全部加密密钥。
                </span>
                {confirmClearAll ? (
                  <div className="flex items-center gap-2">
                    <Button
                      variant="secondary"
                      size="xs"
                      onClick={() => setConfirmClearAll(false)}
                    >
                      取消
                    </Button>
                    <Button
                      variant="danger"
                      size="xs"
                      data-testid="confirm-clear-all-secrets-btn"
                      disabled={!bridge || clearingAllSecrets}
                      onClick={() => void handleClearAllSecrets()}
                    >
                      {clearingAllSecrets ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : null}
                      <span>确认清空全部密钥</span>
                    </Button>
                  </div>
                ) : (
                  <Button
                    variant="danger-soft"
                    size="xs"
                    data-testid="clear-all-secrets-btn"
                    disabled={!bridge}
                    onClick={() => setConfirmClearAll(true)}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    <span>清除全部加密密钥</span>
                  </Button>
                )}
              </div>
            </section>

            {/* Backend Engine Diagnostics Card */}
            <section className="rounded-xl border border-hairline bg-surface p-5 shadow-soft">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Server className="h-4 w-4 text-brand dark:text-brand-hover" />
                  <h2 className="text-[15px] font-semibold text-ink-primary">
                    本地推理引擎健康状态
                  </h2>
                </div>
                <Button
                  variant="secondary"
                  size="xs"
                  data-testid="settings-restart-backend-btn"
                  disabled={!bridgeAvailable || restartingEngine}
                  onClick={() => void handleRestartEngine()}
                >
                  <RefreshCw
                    className={cn('h-3.5 w-3.5', restartingEngine && 'animate-spin')}
                  />
                  <span>{restartingEngine ? '重启中…' : '重启本地引擎'}</span>
                </Button>
              </div>

              <dl className="mt-4 space-y-2.5 text-xs">
                <div className="flex items-center justify-between gap-4">
                  <dt className="text-ink-muted">服务地址（仅限本机回环）</dt>
                  <dd className="font-mono text-[11px] text-ink-primary">
                    {connection?.baseUrl ?? '未连接'}
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-4">
                  <dt className="text-ink-muted">引擎版本</dt>
                  <dd className="tabular-nums-strict font-mono text-[11px] text-ink-primary">
                    {connection?.version ?? appStatus?.version
                      ? `v${connection?.version ?? appStatus?.version}`
                      : '—'}
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-4">
                  <dt className="text-ink-muted">实时通道（WebSocket）</dt>
                  <dd className="text-ink-primary">{wsState}</dd>
                </div>
                <div className="flex items-center justify-between gap-4">
                  <dt className="text-ink-muted">托管模式</dt>
                  <dd className="text-ink-primary">
                    {connection?.mode ?? appStatus?.mode ?? '未接入桌面桥接'}
                  </dd>
                </div>
              </dl>
            </section>

            {/* Wave 18 / M18-FE-001：运行日志与脱敏诊断包 */}
            <section
              data-testid="diagnostics-export-card"
              className="rounded-xl border border-hairline bg-surface p-5 shadow-soft"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <FolderOpen className="h-4 w-4 text-brand dark:text-brand-hover" />
                  <h2 className="text-[15px] font-semibold text-ink-primary">
                    运行日志与诊断包
                  </h2>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    variant="secondary"
                    size="xs"
                    data-testid="open-logs-dir-btn"
                    disabled={!bridge?.openLogsDirectory || openingLogsDir}
                    title={
                      bridge?.openLogsDirectory
                        ? '在文件管理器中打开日志目录'
                        : '打开日志目录仅在桌面客户端中可用'
                    }
                    onClick={() => void handleOpenLogsDirectory()}
                  >
                    {openingLogsDir ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <FolderOpen className="h-3.5 w-3.5" />
                    )}
                    <span>打开日志目录</span>
                  </Button>
                  <Button
                    variant="primary"
                    size="xs"
                    data-testid="export-diagnostics-btn"
                    disabled={!apiClient || exportingDiagnostics}
                    title={
                      apiClient
                        ? '导出脱敏诊断包（zip）'
                        : '本地引擎尚未就绪，稍后即可导出'
                    }
                    onClick={() => void handleExportDiagnostics()}
                  >
                    {exportingDiagnostics ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Download className="h-3.5 w-3.5" />
                    )}
                    <span>{exportingDiagnostics ? '正在生成…' : '导出诊断包'}</span>
                  </Button>
                </div>
              </div>

              <p className="mt-2 text-xs leading-relaxed text-ink-secondary">
                日志按天滚动保存于本机日志目录（保留 7 天 / 上限 50 MB）。诊断包为脱敏
                zip：仅含版本与环境信息、设置快照与最近日志（关闭文件日志时不带日志）；不含音频、转写正文、知识库正文与任何密钥。
              </p>

              {diagnosticsExportStatus ? (
                <div
                  data-testid="export-diagnostics-status"
                  role="status"
                  className={cn(
                    'mt-3 flex items-start gap-2 rounded-lg border p-3 text-xs',
                    diagnosticsExportStatus.kind === 'success'
                      ? 'border-status-success/30 bg-status-success/10 text-emerald-800 dark:text-emerald-200'
                      : 'border-status-danger/25 bg-status-danger/10 text-rose-700 dark:text-rose-300',
                  )}
                >
                  {diagnosticsExportStatus.kind === 'success' ? (
                    <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-status-success" />
                  ) : (
                    <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-status-danger" />
                  )}
                  <span className="break-all">{diagnosticsExportStatus.message}</span>
                </div>
              ) : null}
            </section>

            {/* Wave 18 / M18-FE-003：客户端自动更新 */}
            <section
              data-testid="update-card"
              className="rounded-xl border border-hairline bg-surface p-5 shadow-soft"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <RefreshCw className="h-4 w-4 text-brand dark:text-brand-hover" />
                  <h2 className="text-[15px] font-semibold text-ink-primary">
                    客户端更新
                  </h2>
                </div>
                <Button
                  variant="secondary"
                  size="xs"
                  data-testid="check-update-btn"
                  disabled={
                    !bridge?.checkForUpdates ||
                    checkingUpdate ||
                    updateState?.phase === 'checking' ||
                    updateState?.phase === 'downloading'
                  }
                  title={
                    bridge?.checkForUpdates
                      ? '立即向更新源检查新版本'
                      : '检查更新仅在桌面客户端中可用'
                  }
                  onClick={() => void handleCheckForUpdates()}
                >
                  {checkingUpdate || updateState?.phase === 'checking' ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <RefreshCw className="h-3.5 w-3.5" />
                  )}
                  <span>
                    {checkingUpdate || updateState?.phase === 'checking'
                      ? '正在检查…'
                      : '检查更新'}
                  </span>
                </Button>
              </div>

              <p
                data-testid="update-status-text"
                role="status"
                className={cn(
                  'mt-2 text-xs leading-relaxed',
                  updateState?.phase === 'error'
                    ? 'text-rose-700 dark:text-rose-300'
                    : 'text-ink-secondary',
                )}
              >
                {updateState?.message ?? '检查更新仅在桌面客户端中可用'}
              </p>

              {updateState?.phase === 'downloading' &&
              typeof updateState.progressPercent === 'number' ? (
                <div
                  data-testid="update-download-progress"
                  className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-subtle"
                  role="progressbar"
                  aria-valuenow={updateState.progressPercent}
                  aria-valuemin={0}
                  aria-valuemax={100}
                >
                  <div
                    className="h-full rounded-full bg-brand transition-all"
                    style={{ width: `${updateState.progressPercent}%` }}
                  />
                </div>
              ) : null}

              {updateState?.phase === 'downloaded' ? (
                <div className="mt-3 space-y-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      variant="primary"
                      size="xs"
                      data-testid="install-update-now-btn"
                      disabled={updateState.installDeferred}
                      onClick={() => void handleInstallUpdateNow()}
                    >
                      <span>立即重启安装</span>
                    </Button>
                    <Button
                      variant="secondary"
                      size="xs"
                      data-testid="install-update-later-btn"
                      disabled={updateState.installOnQuit}
                      onClick={() => void handleDeferUpdateInstall()}
                    >
                      <span>重启后安装</span>
                    </Button>
                  </div>
                  {updateState.installDeferred ? (
                    <p
                      data-testid="update-install-deferred"
                      className="text-xs text-amber-800 dark:text-amber-200"
                    >
                      会议进行中，结束后再提示安装。
                    </p>
                  ) : null}
                  {updateState.installOnQuit ? (
                    <p
                      data-testid="update-install-on-quit"
                      className="text-xs text-emerald-800 dark:text-emerald-200"
                    >
                      已设置：下次退出并重启后安装。
                    </p>
                  ) : null}
                </div>
              ) : null}

              <p className="mt-2 text-[11px] leading-relaxed text-ink-muted">
                更新源由构建期 MC_UPDATE_URL 注入；未配置时不发起任何更新请求。下载完成并通过
                SHA512 校验后，需由你确认「立即重启安装」或「重启后安装」，不会静默安装。
              </p>
            </section>
          </div>
        ) : null}

        {activeCategory === 'mcp' ? <McpSettingsPanel /> : null}
            </div>
          </div>
        </section>
      </div>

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
