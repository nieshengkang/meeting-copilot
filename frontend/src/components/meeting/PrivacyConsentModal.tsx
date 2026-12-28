import { ShieldCheck, X } from 'lucide-react';
import { createPortal } from 'react-dom';
import { useSettingsStore } from '../../stores/settingsStore';
import type { AppSettings, LlmProfile } from '../../types/contract';
import { Button } from '../ui';

export type DataSendTargetKind = 'cloud' | 'local' | 'custom' | 'mock' | 'unset';

export interface DataSendTargetSummary {
  kind: DataSendTargetKind;
  kindLabel: string;
  name: string;
  host: string | null;
  label: string;
}

export type DataSendScopeId =
  | 'audio-stream'
  | 'hotwords'
  | 'document-chunks'
  | 'retrieval-query'
  | 'questions'
  | 'evidence'
  | 'transcript-stage-summary'
  | 'action-extraction'
  | 'term-extraction';

export interface DataSendScopeRow {
  id: DataSendScopeId;
  label: string;
  detail: string;
  target: DataSendTargetSummary;
  group: 'listening' | 'knowledge' | 'post-meeting';
}

const TARGET_KIND_LABEL: Record<DataSendTargetKind, string> = {
  cloud: '云端',
  local: '本机服务',
  custom: '自定义地址',
  mock: '本地模拟（不外发）',
  unset: '未配置（不发送）',
};

const KNOWN_CLOUD_HOST_SUFFIXES = [
  'dashscope.aliyuncs.com',
  'api.deepseek.com',
  'generativelanguage.googleapis.com',
];

function parseHost(raw: string | null | undefined): { hostname: string; display: string } | null {
  const value = (raw ?? '').trim();
  if (!/^https?:\/\//i.test(value) || /[\\\s]/.test(value)) {
    return null;
  }
  try {
    const url = new URL(value);
    if (!url.hostname) {
      return null;
    }
    const hostname = url.hostname.toLowerCase();
    return { hostname, display: url.port ? `${hostname}:${url.port}` : hostname };
  } catch {
    return null;
  }
}

function isLoopbackHostname(hostname: string): boolean {
  return (
    hostname === 'localhost' ||
    hostname === '[::1]' ||
    /^127(?:\.\d{1,3}){3}$/.test(hostname)
  );
}

function classifyHostname(hostname: string): 'cloud' | 'local' | 'custom' {
  if (isLoopbackHostname(hostname)) {
    return 'local';
  }
  if (KNOWN_CLOUD_HOST_SUFFIXES.some((suffix) => hostname === suffix || hostname.endsWith(`.${suffix}`))) {
    return 'cloud';
  }
  return 'custom';
}

function makeTarget(
  kind: DataSendTargetKind,
  name: string,
  host: string | null = null,
): DataSendTargetSummary {
  const suffix = host ? ` · ${host}` : '';
  const label =
    kind === 'mock' || kind === 'unset' ? name : `${name}（${TARGET_KIND_LABEL[kind]}${suffix}）`;
  return { kind, kindLabel: TARGET_KIND_LABEL[kind], name, host, label };
}

const ASR_PROVIDER_NAMES: Record<string, string> = {
  volcengine: '火山引擎豆包 ASR',
  dashscope: '阿里云百炼 ASR',
  tencent: '腾讯云 ASR',
};

const CLOUD_LLM_PROVIDERS = new Set(['qwen', 'dashscope', 'deepseek', 'gemini']);
const CLOUD_EMBEDDING_PROVIDERS = new Set(['qwen', 'dashscope']);

export function resolveAsrTarget(settings: AppSettings): DataSendTargetSummary {
  const provider = (settings.asr.provider || '').trim().toLowerCase();
  if (provider === 'mock') {
    return makeTarget('mock', '演示模式（本地模拟，不外发）');
  }
  if (ASR_PROVIDER_NAMES[provider]) {
    return makeTarget('cloud', ASR_PROVIDER_NAMES[provider]);
  }
  if (!provider) {
    return makeTarget('unset', '未配置（不发送）');
  }
  return makeTarget('custom', provider);
}

function describeLlmProfile(profile: LlmProfile): DataSendTargetSummary {
  const provider = (profile.provider || '').trim().toLowerCase();
  if (provider === 'mock') {
    return makeTarget('mock', '演示模式（本地模拟，不外发）');
  }
  const host = parseHost(profile.base_url);
  if (host) {
    return makeTarget(classifyHostname(host.hostname), profile.name || profile.model || provider, host.display);
  }
  if (profile.base_url?.trim()) return makeTarget('custom', '自定义地址（目标待确认）');
  if (provider === 'ollama') {
    return makeTarget('local', profile.name || 'Ollama 本地模型');
  }
  if (CLOUD_LLM_PROVIDERS.has(provider)) {
    return makeTarget('cloud', profile.name || profile.model || provider);
  }
  return makeTarget('unset', '未配置（不发送）');
}

export function resolveLlmTarget(settings: AppSettings): DataSendTargetSummary {
  const profile =
    settings.llm.profiles.find((item) => item.id === settings.llm.primary_profile_id) ??
    settings.llm.profiles[0];
  if (!profile) {
    return makeTarget('unset', '未配置（不发送）');
  }
  return describeLlmProfile(profile);
}

export function resolveLlmFallbackTarget(settings: AppSettings): DataSendTargetSummary | null {
  if (!settings.llm.fallback_profile_id) {
    return null;
  }
  const profile = settings.llm.profiles.find((item) => item.id === settings.llm.fallback_profile_id);
  return profile ? describeLlmProfile(profile) : null;
}

export function resolveEmbeddingTarget(settings: AppSettings): DataSendTargetSummary {
  const provider = (settings.embedding.provider || '').trim().toLowerCase();
  if (provider === 'mock') {
    return makeTarget('mock', '演示模式（本地模拟，不外发）');
  }
  const host = parseHost(settings.embedding.base_url);
  const displayName =
    provider === 'qwen'
      ? '通义千问 Embedding'
      : provider === 'ollama'
        ? 'Ollama Embedding'
        : provider === 'openai_compatible'
          ? 'OpenAI 兼容 Embedding'
          : provider || '向量模型';
  if (host) {
    return makeTarget(classifyHostname(host.hostname), displayName, host.display);
  }
  if (settings.embedding.base_url?.trim()) return makeTarget('custom', '自定义地址（目标待确认）');
  if (provider === 'ollama') {
    return makeTarget('local', displayName);
  }
  if (CLOUD_EMBEDDING_PROVIDERS.has(provider)) {
    return makeTarget('cloud', displayName);
  }
  return makeTarget('unset', '未配置（不发送）');
}

export type ServiceConfigurationKind = 'cloud' | 'local' | 'mixed' | 'custom' | 'mock' | 'unset';

export function classifyServiceConfiguration(settings: AppSettings): ServiceConfigurationKind {
  const kinds = [
    resolveAsrTarget(settings).kind,
    resolveLlmTarget(settings).kind,
    resolveEmbeddingTarget(settings).kind,
    resolveLlmFallbackTarget(settings)?.kind ?? 'unset',
  ].filter((kind) => kind !== 'mock' && kind !== 'unset');
  if (kinds.includes('custom')) {
    return 'custom';
  }
  if (kinds.includes('cloud') && kinds.includes('local')) {
    return 'mixed';
  }
  if (kinds.includes('cloud')) {
    return 'cloud';
  }
  if (kinds.includes('local')) {
    return 'local';
  }
  return kinds.length === 0 && resolveAsrTarget(settings).kind === 'mock' ? 'mock' : 'unset';
}

export function serviceConfigurationKindLabel(kind: ServiceConfigurationKind): string {
  switch (kind) {
    case 'cloud':
      return '云端';
    case 'local':
      return '本地';
    case 'mixed':
      return '混合（云端 + 本机服务）';
    case 'custom':
      return '含自定义地址';
    case 'mock':
      return '演示模式（本地模拟）';
    default:
      return '未配置';
  }
}

export function buildDataSendScopeRows(settings: AppSettings): DataSendScopeRow[] {
  const asr = resolveAsrTarget(settings);
  const llm = resolveLlmTarget(settings);
  const embedding = resolveEmbeddingTarget(settings);

  return [
    {
      id: 'audio-stream',
      label: '音频流',
      group: 'listening',
      detail:
        '开始监听后，系统回采记录他人的声音。仅在麦克风开启时发送我的声音。每路音频按 16 kHz / 16 bit / 单声道 PCM、40 ms 帧发送至语音识别服务。',
      target: asr,
    },
    {
      id: 'hotwords',
      label: '热词',
      group: 'listening',
      detail: settings.asr.hotwords_enabled
        ? '热词增强已开启：发送启用术语表词条、会议标题、关联知识库文档名与章节标题（最多 100 词、单条 2–32 字）；不发送文档正文。'
        : '热词增强已关闭：不发送热词。开启后只发送术语 / 标题级词条，不发送文档正文。',
      target: asr,
    },
    {
      id: 'document-chunks',
      label: '文档分块',
      group: 'knowledge',
      detail:
        '导入、重建索引或重新解析时，逐块发送分块正文（含章节路径）至 Embedding 服务；检索测试输入的查询文本也会发送。',
      target: embedding,
    },
    {
      id: 'retrieval-query',
      label: '知识库查询',
      group: 'listening',
      detail: '有可检索内容时，解释和重新生成会发送当前段原文与会议标题。查历史会发送问题、划词选中内容和会议标题。关联原卡不会额外发送段落原文给向量模型。即使最终无命中，向量检索也可能产生费用。',
      target: embedding,
    },
    {
      id: 'questions',
      label: '问题',
      group: 'listening',
      detail: '查历史有有效命中时，发送问题、划词选中内容、明确关联的所在段原文、会议标题和滚动上下文。未成段发言不自动加入。空库或零有效命中由本地提示，不调用回答大模型。追问不自动切换备用模型。',
      target: llm,
    },
    {
      id: 'evidence',
      label: '证据',
      group: 'listening',
      detail:
        '解释与追问时，发送知识库检索命中的片段（文档名、版本、章节路径、原文摘录、引用编号）至解释大模型。',
      target: llm,
    },
    {
      id: 'transcript-stage-summary',
      label: '转写 / 阶段摘要',
      group: 'listening',
      detail:
        '解释或重新生成时，发送当前段原文、说话人名称、会议主题与滚动上下文。手动解释可包含全部新增转写（含麦克风）。滚动部分最多 600 字符，优先最近 3 段原文，再取更早段摘要，超长会截断。生成纪要时发送完整转写、会议主题与时长，长会议按时间窗生成阶段摘要后再汇总。',
      target: llm,
    },
    {
      id: 'action-extraction',
      label: '行动项提取',
      group: 'post-meeting',
      detail: '仅在主动确认提取后，向主用模型发送本场最终转写原句、相对时间和必要的说话人显示名。不包含其他会议、知识库正文、声纹、解释或追问。',
      target: llm,
    },
    {
      id: 'term-extraction',
      label: '术语抽取',
      group: 'knowledge',
      detail:
        '点击自动抽取术语时，发送文档分块摘录（每块最多 500 字、总预算 6000 字）及文档名、章节路径至解释大模型。',
      target: llm,
    },
  ];
}

export interface DataSendScopeListProps {
  settings: AppSettings;
  mode?: 'all' | 'listening' | 'knowledge';
  testIdPrefix?: string;
  className?: string;
  variant?: 'cards' | 'rows';
}

export function DataSendScopeList({
  settings,
  mode = 'all',
  testIdPrefix = 'data-send-scope',
  className,
  variant = 'cards',
}: DataSendScopeListProps) {
  const rows = buildDataSendScopeRows(settings).filter(
    (row) => mode === 'all' || row.group === mode,
  );
  if (variant === 'rows') {
    return (
      <ul className={className ?? 'divide-y divide-hairline'}>
        {rows.map((row) => (
          <li
            key={row.id}
            data-testid={`${testIdPrefix}-${row.id}`}
            data-target-kind={row.target.kind}
            className="py-2.5 text-[12px] leading-[18px]"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium text-ink-primary">{row.label}</span>
              <span className="text-[11.5px] text-ink-secondary">
                发送至 <span data-testid={`${testIdPrefix}-${row.id}-target`} className="font-medium text-ink-primary">{row.target.label}</span>
              </span>
            </div>
            <p className="mt-0.5 text-ink-secondary">{row.detail}</p>
          </li>
        ))}
      </ul>
    );
  }
  return (
    <ul className={className ?? 'space-y-2'}>
      {rows.map((row) => (
        <li
          key={row.id}
          data-testid={`${testIdPrefix}-${row.id}`}
          data-target-kind={row.target.kind}
          className="rounded-lg border border-hairline bg-surface px-3 py-2 text-[11.5px] leading-[18px]"
        >
          <div className="flex flex-wrap items-center justify-between gap-1.5">
            <span className="font-semibold text-ink-primary">{row.label}</span>
            <span className="text-[11px] text-ink-secondary">
              发送至 <span data-testid={`${testIdPrefix}-${row.id}-target`}>{row.target.label}</span>
            </span>
          </div>
          <p className="mt-0.5 text-ink-secondary">{row.detail}</p>
        </li>
      ))}
    </ul>
  );
}

export interface DataSendTargetSummaryListProps {
  settings: AppSettings;
  testIdPrefix?: string;
  variant?: 'cards' | 'rows';
}

export function DataSendTargetSummaryList({
  settings,
  testIdPrefix = 'data-send-target',
  variant = 'cards',
}: DataSendTargetSummaryListProps) {
  const rows = [
    { id: 'asr', label: '语音识别（音频流、热词）', target: resolveAsrTarget(settings) },
    {
      id: 'llm',
      label: '解释大模型（问题、证据、转写 / 阶段摘要、术语抽取）',
      target: resolveLlmTarget(settings),
    },
    { id: 'embedding', label: '向量模型（文档分块、知识库查询）', target: resolveEmbeddingTarget(settings) },
  ];
  const fallback = resolveLlmFallbackTarget(settings);
  const fallbackNotice = fallback ? (
    <div data-testid={`${testIdPrefix}-fallback`} className="border-t border-hairline py-2 text-[11.5px] text-ink-secondary">
      备用解释大模型 {fallback.label}。仅在解释或重新生成超时、空答或输出不完整时，可能自动重试一次，向备用模型发送当前段、说话人、标题、滚动上下文和检索证据。
    </div>
  ) : null;
  if (variant === 'rows') {
    return (
      <div className="rounded-[8px] bg-subtle/60 px-3.5 py-1.5 text-[12px] leading-[18px]">
        <div className="divide-y divide-hairline">
          {rows.map((row) => (
            <div key={row.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span className="text-ink-secondary">{row.label}</span>
              <span
                data-testid={`${testIdPrefix}-${row.id}`}
                data-target-kind={row.target.kind}
                className="font-medium text-ink-primary"
              >
                {row.target.label}
              </span>
            </div>
          ))}
        </div>
        {fallbackNotice}
      </div>
    );
  }
  return (
    <div className="space-y-1 rounded-lg border border-hairline bg-subtle/45 px-3 py-2 text-[11.5px] leading-[18px]">
      {rows.map((row) => (
        <div key={row.id} className="flex flex-wrap items-center justify-between gap-1.5">
          <span className="text-ink-secondary">{row.label}</span>
          <span
            data-testid={`${testIdPrefix}-${row.id}`}
            data-target-kind={row.target.kind}
            className="font-medium text-ink-primary"
          >
            {row.target.label}
          </span>
        </div>
      ))}
      {fallbackNotice}
    </div>
  );
}

export interface PrivacyConsentModalProps {
  open: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

export function PrivacyConsentModal({
  open,
  onConfirm,
  onCancel,
}: PrivacyConsentModalProps) {
  const settings = useSettingsStore((state) => state.settings);

  if (!open) {
    return null;
  }

  const configKind = classifyServiceConfiguration(settings);
  const configKindLabel = serviceConfigurationKindLabel(configKind);

  const modalNode = (
    <div
      className="fixed inset-0 z-[65] flex items-center justify-center bg-[#14274b]/35 p-4 backdrop-blur-[4px] dark:bg-black/60"
      role="dialog"
      aria-modal="true"
      aria-labelledby="privacy-consent-title"
      data-testid="privacy-consent-modal"
    >
      <div className="flex max-h-[92vh] w-full max-w-[844px] flex-col rounded-[20px] border border-hairline bg-surface text-ink-primary shadow-modal">
        <div className="flex items-center justify-between border-b border-hairline px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-[38px] w-[38px] shrink-0 items-center justify-center rounded-[10px] bg-brand-soft">
              <ShieldCheck size={21} className="text-brand" />
            </div>
            <div>
              <h2
                id="privacy-consent-title"
                className="text-lg font-semibold text-ink-primary"
              >
                首次监听隐私与合规提示
              </h2>
              <p className="mt-0.5 text-xs text-ink-secondary">
                开始实时音频监听前，请确认以下隐私保护与会议合规约定
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onCancel}
            className="rounded-lg p-1.5 text-ink-muted transition-colors hover:bg-subtle hover:text-ink-primary"
            aria-label="关闭弹窗"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-[24px] py-[18px] text-sm text-ink-secondary">
          <div className="rounded-[10px] bg-subtle px-[16px] py-3 text-[12.5px] leading-[20px] text-ink-primary">
            <div className="flex items-center gap-1.5 font-bold text-ink-primary">
              <ShieldCheck className="h-4 w-4 shrink-0 text-brand" />
              <span>先看清数据发送范围，再开始监听</span>
            </div>
            <ul className="mt-2 space-y-1.5 text-[12px] leading-[19px] text-ink-secondary">
              <li>
                · <strong className="text-ink-primary">本地保存不等于本地处理</strong>
                ：转写记录、声纹特征与知识库文件保存在您的本机，不做云端同步或多人共享；但下面的发送目标会按当前服务配置把相应内容发送出去。
              </li>
              <li>
                · <strong className="text-ink-primary">默认不保存原始音频</strong>
                ：监听流仅在内存中重采样并实时转写，绝不默认向硬盘保存录音文件；音频流仍会发送至当前语音识别服务。
              </li>
              <li>
                · <strong className="text-ink-primary">按当前服务配置发送</strong>
                ：目标与内容以本页「数据发送范围」为准，可在「系统设置 → 模型与服务商」修改服务商与 Base URL。
              </li>
            </ul>
          </div>

          <div data-testid="privacy-consent-data-scope" className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-[12.5px] font-semibold text-ink-primary">
                数据发送范围（按当前服务配置）
              </h3>
              <span
                data-testid="privacy-config-kind"
                className="rounded-full border border-hairline bg-subtle px-2 py-0.5 text-[10.5px] text-ink-secondary"
              >
                当前服务配置：{configKindLabel}
              </span>
            </div>
            <DataSendTargetSummaryList settings={settings} variant="rows" testIdPrefix="privacy-target" />
            <p className="text-[11px] leading-[17px] text-ink-muted">
              本次监听相关的发送项：
            </p>
            <DataSendScopeList settings={settings} mode="listening" variant="rows" className="ling-scope-list divide-y divide-hairline" testIdPrefix="privacy-send-scope" />
            <p className="text-[11px] leading-[17px] text-ink-muted">
              知识库操作（不在本次监听中发生）：
            </p>
            <DataSendScopeList settings={settings} mode="knowledge" variant="rows" className="ling-scope-list divide-y divide-hairline" testIdPrefix="privacy-send-scope" />
          </div>

          <p className="text-[11px] leading-[17px] text-ink-muted">
            完整说明见「帮助中心 → 隐私与安全」与「系统设置 → 系统诊断与安全 → 数据发送范围」。本说明不改变既有确认范围：仅在本次应用会话内有效，不持久化。
          </p>
        </div>

        <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 rounded-b-2xl border-t border-hairline px-[24px] py-[14px]">
          <span className="text-[11.5px] text-ink-muted">
            请确保符合您所在团队的会议录制/转写合规要求
          </span>
          <div className="flex items-center gap-2">
            <Button variant="secondary" size="md" onClick={onCancel}>
              取消
            </Button>
            <Button
              variant="primary"
              size="md"
              data-testid="confirm-privacy-consent"
              onClick={onConfirm}
            >
              我已知晓，开始监听
            </Button>
          </div>
        </div>
      </div>
    </div>
  );

  return typeof document !== 'undefined' ? createPortal(modalNode, document.body) : modalNode;
}
