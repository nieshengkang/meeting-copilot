import { useEffect, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Download,
  FileJson,
  KeyRound,
  Loader2,
  Lock,
  ShieldCheck,
  Upload,
} from 'lucide-react';
import type {
  PortableAppSettings,
  SettingsImportPreview,
} from '../../types/bridge';
import type { AppSettings } from '../../types/contract';
import {
  Badge,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  Switch,
} from '../ui';

const MIN_PASSPHRASE_LENGTH = 6;

const THEME_LABELS: Record<string, string> = {
  light: '浅色模式',
  dark: '暗黑模式',
  system: '跟随系统',
};

const VERBOSITY_LABELS: Record<string, string> = {
  concise: '简洁模式',
  standard: '标准模式',
  detailed: '详细模式',
};

export function stripElectronIpcPrefix(err: unknown): string {
  const raw = err instanceof Error ? err.message : String(err);
  return raw
    .replace(/^Error invoking remote method '[^']+':\s*/i, '')
    .replace(/^Error:\s*/i, '')
    .trim();
}

export function toPortableAppSettings(settings: AppSettings): PortableAppSettings {
  return {
    audio: {
      mic_enabled: settings.audio.mic_enabled,
    },
    asr: {
      provider: settings.asr.provider,
      app_id: settings.asr.app_id ?? '',
      engine: settings.asr.engine,
      hotwords_enabled: settings.asr.hotwords_enabled,
    },
    llm: {
      primary_profile_id: settings.llm.primary_profile_id,
      fallback_profile_id: settings.llm.fallback_profile_id,
      profiles: settings.llm.profiles.map((p) => ({
        id: p.id,
        name: p.name,
        provider: p.provider,
        base_url: p.base_url,
        model: p.model,
      })),
    },
    embedding: {
      provider: settings.embedding.provider,
      base_url: settings.embedding.base_url,
      model: settings.embedding.model,
    },
    explain: {
      verbosity: settings.explain.verbosity,
      explain_self: settings.explain.explain_self,
      pause_seconds: settings.explain.pause_seconds,
      max_chars: settings.explain.max_chars,
      max_seconds: settings.explain.max_seconds,
    },
  };
}

function formatExportTimestamp(iso: string): string {
  if (!iso) {
    return '未知时间';
  }
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) {
    return iso;
  }
  return d.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
}

export interface ExportSettingsModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  savedSecretCount: number;
  encryptionAvailable: boolean;
  busy: boolean;
  error: string | null;
  onClearError?: () => void;
  onConfirmExport: (options: { includeSecrets: boolean; passphrase: string }) => Promise<void>;
}

export function ExportSettingsModal({
  open,
  onOpenChange,
  savedSecretCount,
  encryptionAvailable,
  busy,
  error,
  onClearError,
  onConfirmExport,
}: ExportSettingsModalProps) {
  const canIncludeSecrets = encryptionAvailable && savedSecretCount > 0;
  const [includeSecrets, setIncludeSecrets] = useState(canIncludeSecrets);
  const [passphrase, setPassphrase] = useState('');
  const [confirmPassphrase, setConfirmPassphrase] = useState('');
  const [validationError, setValidationError] = useState<string | null>(null);

  useEffect(() => {
    setIncludeSecrets(canIncludeSecrets);
    setPassphrase('');
    setConfirmPassphrase('');
    setValidationError(null);
  }, [open, canIncludeSecrets]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) {
      return;
    }
    setValidationError(null);
    onClearError?.();
    if (includeSecrets) {
      if (passphrase.length < MIN_PASSPHRASE_LENGTH) {
        setValidationError(`迁移口令至少需要 ${MIN_PASSPHRASE_LENGTH} 个字符`);
        return;
      }
      if (passphrase !== confirmPassphrase) {
        setValidationError('两次输入的迁移口令不一致，请检查后重试');
        return;
      }
    }
    await onConfirmExport({
      includeSecrets: includeSecrets && canIncludeSecrets,
      passphrase: includeSecrets ? passphrase : '',
    });
  };

  const displayError = validationError ?? error;

  return (
    <Dialog open={open} onOpenChange={(next) => (!busy ? onOpenChange(next) : undefined)}>
      <DialogContent
        data-testid="settings-export-dialog"
        hideCloseButton={busy}
        onEscapeKeyDown={(e) => {
          if (busy) {
            e.preventDefault();
          }
        }}
        onPointerDownOutside={(e) => {
          if (busy) {
            e.preventDefault();
          }
        }}
        className="max-w-[480px] gap-4 p-6"
      >
        <DialogHeader>
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-callout text-brand dark:text-brand-hover">
              <Download className="h-4.5 w-4.5" />
            </div>
            <div>
              <DialogTitle>导出系统设置</DialogTitle>
              <DialogDescription>
                打包为便携配置文件，方便在另一台电脑一键还原使用
              </DialogDescription>
            </div>
          </div>
        </DialogHeader>

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
          {/* Export scope summary */}
          <div className="space-y-1.5 rounded-xl border border-hairline bg-canvas/80 p-3.5 text-xs text-ink-secondary">
            <div className="font-semibold text-ink-primary">将包含以下配置内容：</div>
            <ul className="space-y-1.5 pl-1">
              <li className="flex items-center gap-1.5">
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-status-success" />
                <span>语音识别、主备大模型档案、向量模型及解释分段参数</span>
              </li>
              <li className="flex items-center gap-1.5">
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-status-success" />
                <span>外观主题偏好与侧边栏展开状态</span>
              </li>
              <li className="flex items-center gap-1.5">
                <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-brand dark:text-brand-hover" />
                <span>自动剔除本机硬件音频设备 ID，跨电脑导入不破坏录音设备</span>
              </li>
              <li className="flex items-center gap-1.5">
                <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-brand dark:text-brand-hover" />
                <span>
                  网络模式、代理地址、NO_PROXY 与代理密码属于本机配置，不会写入导出 JSON
                </span>
              </li>
            </ul>
          </div>

          {/* Encrypted secrets toggle */}
          <div className="rounded-xl border border-callout-border bg-callout/70 p-3.5">
            <div className="flex items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-1.5">
                  <KeyRound className="h-3.5 w-3.5 text-brand dark:text-brand-hover" />
                  <span className="text-sm font-medium text-ink-primary">
                    包含 API 密钥（加密保护）
                  </span>
                  <Badge
                    variant={canIncludeSecrets ? 'brand' : 'default'}
                    size="sm"
                    shape="pill"
                  >
                    {canIncludeSecrets ? `${savedSecretCount} 项已存密钥` : '暂无已存密钥'}
                  </Badge>
                </div>
                <p className="mt-1 text-[11px] leading-relaxed text-ink-secondary">
                  {canIncludeSecrets
                    ? '使用 AES-256-GCM + 临时口令加密封装，永不明文落盘；关闭则导出脱敏配置。'
                    : encryptionAvailable
                      ? '当前尚未保存任何云端 API 密钥，将仅导出非敏感配置。'
                      : '系统加密存储不可用，仅支持导出非敏感配置。'}
                </p>
              </div>
              <Switch
                data-testid="export-include-secrets-switch"
                checked={includeSecrets && canIncludeSecrets}
                disabled={!canIncludeSecrets || busy}
                onCheckedChange={(checked) => {
                  setIncludeSecrets(checked);
                  setValidationError(null);
                  onClearError?.();
                }}
                aria-label="包含加密 API 密钥"
              />
            </div>

            {includeSecrets && canIncludeSecrets ? (
              <div className="mt-3.5 space-y-3 border-t border-hairline pt-3.5">
                <div>
                  <label
                    htmlFor="export-passphrase-input"
                    className="block text-xs font-medium text-ink-primary"
                  >
                    设置迁移口令（至少 {MIN_PASSPHRASE_LENGTH} 位）
                  </label>
                  <Input
                    id="export-passphrase-input"
                    data-testid="export-passphrase-input"
                    type="password"
                    autoComplete="new-password"
                    value={passphrase}
                    disabled={busy}
                    onChange={(e) => {
                      setPassphrase(e.target.value);
                      setValidationError(null);
                      onClearError?.();
                    }}
                    placeholder="请设置一个临时口令，在新电脑导入时输入"
                    className="mt-1.5"
                  />
                </div>

                <div>
                  <label
                    htmlFor="export-passphrase-confirm-input"
                    className="block text-xs font-medium text-ink-primary"
                  >
                    确认迁移口令
                  </label>
                  <Input
                    id="export-passphrase-confirm-input"
                    data-testid="export-passphrase-confirm-input"
                    type="password"
                    autoComplete="new-password"
                    value={confirmPassphrase}
                    disabled={busy}
                    onChange={(e) => {
                      setConfirmPassphrase(e.target.value);
                      setValidationError(null);
                      onClearError?.();
                    }}
                    placeholder="再次输入迁移口令以防拼写失误"
                    className="mt-1.5"
                  />
                </div>
              </div>
            ) : null}
          </div>

          {displayError ? (
            <div
              role="alert"
              data-testid="export-error-alert"
              className="flex items-start gap-2 rounded-lg border border-status-danger/30 bg-status-danger/10 px-3 py-2.5 text-xs text-rose-700 dark:text-rose-300"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-status-danger" />
              <span>{displayError}</span>
            </div>
          ) : null}

          <DialogFooter className="pt-1">
            <Button
              type="button"
              variant="secondary"
              size="sm"
              disabled={busy}
              onClick={() => onOpenChange(false)}
            >
              取消
            </Button>
            <Button
              type="submit"
              variant="primary"
              size="sm"
              data-testid="export-confirm-btn"
              disabled={busy}
            >
              {busy ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Download className="h-3.5 w-3.5" />
              )}
              <span>{busy ? '正在导出…' : '选择位置并导出'}</span>
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export interface PendingImportState {
  importToken: string;
  fileName: string;
  preview: SettingsImportPreview;
}

export interface ImportSettingsModalProps {
  pending: PendingImportState | null;
  onClose: () => void;
  busy: boolean;
  error: string | null;
  onClearError?: () => void;
  onConfirmImport: (passphrase: string) => Promise<void>;
}

export function ImportSettingsModal({
  pending,
  onClose,
  busy,
  error,
  onClearError,
  onConfirmImport,
}: ImportSettingsModalProps) {
  const [passphrase, setPassphrase] = useState('');
  const [validationError, setValidationError] = useState<string | null>(null);

  useEffect(() => {
    setPassphrase('');
    setValidationError(null);
  }, [pending?.importToken]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!pending || busy) {
      return;
    }
    setValidationError(null);
    onClearError?.();
    if (pending.preview.includesSecrets && passphrase.length === 0) {
      setValidationError('请输入导出时设置的迁移口令');
      return;
    }
    await onConfirmImport(passphrase);
  };

  const displayError = validationError ?? error;

  return (
    <Dialog open={Boolean(pending)} onOpenChange={(next) => (!next && !busy ? onClose() : undefined)}>
      <DialogContent
        data-testid="settings-import-dialog"
        hideCloseButton={busy}
        onEscapeKeyDown={(e) => {
          if (busy) {
            e.preventDefault();
          }
        }}
        onPointerDownOutside={(e) => {
          if (busy) {
            e.preventDefault();
          }
        }}
        className="max-w-[500px] gap-4 p-6"
      >
        <DialogHeader>
          <div className="flex items-center gap-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand-soft text-brand dark:text-brand-hover">
              <Upload className="h-4 w-4" />
            </div>
            <div className="min-w-0">
              <DialogTitle>确认导入系统设置</DialogTitle>
              <DialogDescription className="truncate">
                {pending?.fileName ?? '核对配置文件内容并应用到本机'}
              </DialogDescription>
            </div>
          </div>
        </DialogHeader>

        {pending ? (
          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
            {/* File preview summary */}
            <div className="rounded-xl border border-hairline bg-subtle/50 p-4 text-xs">
              <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-2.5">
                <span className="inline-flex items-center gap-1.5 font-medium text-ink-primary">
                  <FileJson className="h-3.5 w-3.5 text-brand dark:text-brand-hover" />
                  <span>v{pending.preview.appVersion}</span>
                  <span className="text-ink-muted">·</span>
                  <span className="text-ink-secondary">
                    {formatExportTimestamp(pending.preview.exportedAt)}
                  </span>
                </span>
                <Badge
                  variant={pending.preview.includesSecrets ? 'brand' : 'default'}
                  size="sm"
                  shape="pill"
                  data-testid="import-secrets-badge"
                >
                  {pending.preview.includesSecrets ? (
                    <>
                      <Lock className="h-3 w-3" />
                      <span>含加密 API 密钥</span>
                    </>
                  ) : (
                    <span>仅基础配置（不含密钥）</span>
                  )}
                </Badge>
              </div>

              <dl className="space-y-2">
                <div className="flex items-center justify-between gap-4">
                  <dt className="text-ink-muted">语音识别</dt>
                  <dd className="truncate font-medium text-ink-primary">
                    {pending.preview.asrProvider} / {pending.preview.asrEngine}
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-4">
                  <dt className="text-ink-muted">主解释模型</dt>
                  <dd className="truncate font-medium text-ink-primary">
                    {pending.preview.primaryLlmName}
                    {pending.preview.primaryLlmModel
                      ? ` (${pending.preview.primaryLlmModel})`
                      : ''}{' '}
                    · 共 {pending.preview.llmProfileCount} 个档案
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-4">
                  <dt className="text-ink-muted">知识库向量</dt>
                  <dd className="truncate font-medium text-ink-primary">
                    {pending.preview.embeddingProvider}
                    {pending.preview.embeddingModel
                      ? ` / ${pending.preview.embeddingModel}`
                      : ''}
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-4">
                  <dt className="text-ink-muted">解释详略 / 主题</dt>
                  <dd className="font-medium text-ink-primary">
                    {VERBOSITY_LABELS[pending.preview.verbosity] ?? pending.preview.verbosity} ·{' '}
                    {THEME_LABELS[pending.preview.theme] ?? pending.preview.theme}
                  </dd>
                </div>
              </dl>
            </div>

            <div className="flex items-start gap-2 rounded-lg border border-brand/20 bg-brand-soft/50 px-3 py-2 text-[11px] text-ink-secondary">
              <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-brand dark:text-brand-hover" />
              <span>
                导入将保留本机当前的扬声器、麦克风与网络/代理配置；
                {pending.preview.includesSecrets
                  ? '解密后的 API 密钥将重新通过本机系统加密落盘。'
                  : '不含密钥的配置不会清除本机已保存的 API 密钥。'}
              </span>
            </div>

            {pending.preview.includesSecrets ? (
              <div>
                <label
                  htmlFor="import-passphrase-input"
                  className="block text-xs font-medium text-ink-primary"
                >
                  输入导出时设置的迁移口令
                </label>
                <Input
                  id="import-passphrase-input"
                  data-testid="import-passphrase-input"
                  type="password"
                  autoComplete="current-password"
                  autoFocus
                  value={passphrase}
                  disabled={busy}
                  onChange={(e) => {
                    setPassphrase(e.target.value);
                    setValidationError(null);
                    onClearError?.();
                  }}
                  placeholder="请输入迁移口令以解密并同步 API 密钥"
                  className="mt-1.5"
                />
              </div>
            ) : null}

            {displayError ? (
              <div
                role="alert"
                data-testid="import-error-alert"
                className="flex items-start gap-2 rounded-lg border border-status-danger/30 bg-status-danger/10 px-3 py-2.5 text-xs text-rose-700 dark:text-rose-300"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-status-danger" />
                <span>{displayError}</span>
              </div>
            ) : null}

            <DialogFooter className="pt-1">
              <Button
                type="button"
                variant="secondary"
                size="sm"
                disabled={busy}
                onClick={onClose}
              >
                取消
              </Button>
              <Button
                type="submit"
                variant="primary"
                size="sm"
                data-testid="import-confirm-btn"
                disabled={busy}
              >
                {busy ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Upload className="h-3.5 w-3.5" />
                )}
                <span>{busy ? '正在导入并应用…' : '确认导入并应用'}</span>
              </Button>
            </DialogFooter>
          </form>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
