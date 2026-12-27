import { useEffect, useState } from 'react';
import {
  AlertCircle,
  Download,
  FileText,
  Loader2,
  Lock,
  Upload,
} from 'lucide-react';
import type {
  PortableAppSettings,
  SettingsImportPreview,
} from '../../types/bridge';
import type { AppSettings } from '../../types/contract';
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  cn,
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

function getPassphraseStrength(passphrase: string): {
  label: string;
  toneClass: string;
} {
  if (passphrase.length === 0) {
    return { label: '', toneClass: '' };
  }
  const hasDigit = /\d/.test(passphrase);
  const hasAlpha = /[a-zA-Z]/.test(passphrase);
  const hasMixed = /[a-z]/.test(passphrase) && /[A-Z]/.test(passphrase);
  if (passphrase.length >= 10 && hasDigit && (hasMixed || /[^a-zA-Z0-9]/.test(passphrase))) {
    return { label: '口令强度：高', toneClass: 'text-status-success' };
  }
  if (passphrase.length >= 6 && (hasDigit || hasAlpha)) {
    return { label: '口令强度：中', toneClass: 'text-brand dark:text-brand-hover' };
  }
  return { label: '口令过短', toneClass: 'text-status-danger' };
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

/**
 * Figma Screen H Panel 3: Dual-mode settings export modal
 * (AES-256-GCM Encrypted Backup vs Sanitized Share Template).
 */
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
    const effectiveIncludeSecrets = includeSecrets && canIncludeSecrets;
    if (effectiveIncludeSecrets) {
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
      includeSecrets: effectiveIncludeSecrets,
      passphrase: effectiveIncludeSecrets ? passphrase : '',
    });
  };

  const displayError = validationError ?? error;
  const encryptedSelected = includeSecrets && canIncludeSecrets;
  const strength = getPassphraseStrength(passphrase);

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
        className="max-h-[90vh] max-w-[560px] gap-4 overflow-y-auto rounded-[18px] p-6"
      >
        <DialogHeader className="space-y-1 text-left">
          <DialogTitle className="text-lg font-semibold leading-6 text-ink-primary">
            导出系统设置
          </DialogTitle>
          <DialogDescription className="text-[13px] leading-5 text-ink-muted">
            迁移不包含本机音频设备、网络策略和代理密码。
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-[16px]">
          {/* Screen H Panel 3: 2-Column Mode Selector Cards */}
          <div className="grid grid-cols-1 gap-[12px] sm:grid-cols-2">
            <button
              type="button"
              disabled={!canIncludeSecrets || busy}
              aria-pressed={encryptedSelected}
              onClick={() => {
                setIncludeSecrets(true);
                setValidationError(null);
                onClearError?.();
              }}
              className={cn(
                'rounded-[10px] border p-[14px] text-left transition-all disabled:cursor-not-allowed disabled:opacity-55',
                encryptedSelected
                  ? 'border-[1.5px] border-brand bg-callout'
                  : 'border-hairline bg-canvas hover:border-border-soft',
              )}
            >
              <div className="flex items-center gap-[7px]">
                <span
                  className={cn(
                    'inline-flex h-[12px] w-[12px] shrink-0 rounded-full border',
                    encryptedSelected
                      ? 'border-brand bg-brand'
                      : 'border-border-soft bg-surface',
                  )}
                />
                <Lock className="h-3.5 w-3.5 shrink-0 text-amber-500" />
                <span
                  className={cn(
                    'text-[13px] font-bold leading-[18px]',
                    encryptedSelected
                      ? 'text-brand dark:text-brand-hover'
                      : 'text-ink-primary',
                  )}
                >
                  加密备份（含 API Key）
                </span>
              </div>
              <p className="mt-[6px] text-[11.5px] leading-[17px] text-ink-secondary">
                {canIncludeSecrets
                  ? '采用 scrypt + AES-256-GCM 口令加密并绑定 AAD 防篡改，适合本人跨电脑一键迁移。'
                  : encryptionAvailable
                    ? '当前尚未保存任何云端 API 密钥，暂无需加密备份。'
                    : '本机系统加密存储不可用，请使用脱敏模板导出。'}
              </p>
            </button>

            <button
              type="button"
              data-testid="export-include-secrets-switch"
              disabled={busy}
              aria-pressed={!encryptedSelected}
              aria-label="脱敏模板（不含密钥）"
              onClick={() => {
                setIncludeSecrets(false);
                setValidationError(null);
                onClearError?.();
              }}
              className={cn(
                'rounded-[10px] border p-[14px] text-left transition-all',
                !encryptedSelected
                  ? 'border-[1.5px] border-brand bg-callout'
                  : 'border-hairline bg-canvas hover:border-border-soft',
              )}
            >
              <div className="flex items-center gap-[7px]">
                <span
                  className={cn(
                    'inline-flex h-[12px] w-[12px] shrink-0 rounded-full border',
                    !encryptedSelected
                      ? 'border-brand bg-brand'
                      : 'border-border-soft bg-surface',
                  )}
                />
                <FileText className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
                <span
                  className={cn(
                    'text-[13px] font-bold leading-[18px]',
                    !encryptedSelected
                      ? 'text-brand dark:text-brand-hover'
                      : 'text-ink-primary',
                  )}
                >
                  脱敏模板（不含密钥）
                </span>
              </div>
              <p className="mt-[6px] text-[11.5px] leading-[17px] text-ink-secondary">
                保留服务商、模型地址和热词等配置，移除全部 API Key。
              </p>
            </button>
          </div>

          {encryptedSelected ? (
            <div className="space-y-[10px]">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label
                  htmlFor="export-passphrase-input"
                  className="text-[12.5px] font-medium text-ink-primary"
                >
                  设置加密口令（至少 {MIN_PASSPHRASE_LENGTH} 位，导入时需输入同一口令）
                </label>
                <span className="rounded-[5px] bg-success-soft px-[8px] py-[2px] text-[11px] font-medium text-status-success">
                  将加密封装 {savedSecretCount} 项本机密钥
                </span>
              </div>

              <div className="relative">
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
                  placeholder="请设置迁移口令，在新电脑导入时输入"
                  className="h-[38px] pr-24"
                />
                {strength.label ? (
                  <span
                    className={cn(
                      'pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-[11.5px] font-medium',
                      strength.toneClass,
                    )}
                  >
                    {strength.label}
                  </span>
                ) : null}
              </div>

              <div>
                <label
                  htmlFor="export-passphrase-confirm-input"
                  className="block text-[12px] font-medium text-ink-secondary"
                >
                  确认加密口令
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
                  placeholder="再次输入加密口令以防拼写失误"
                  className="mt-1 h-[38px]"
                />
              </div>
            </div>
          ) : null}

          {displayError ? (
            <div
              role="alert"
              data-testid="export-error-alert"
              className="flex items-start gap-2 rounded-[8px] border border-status-danger/30 bg-danger-soft px-3 py-2.5 text-xs text-rose-700 dark:text-rose-300"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-status-danger" />
              <span>{displayError}</span>
            </div>
          ) : null}

          <DialogFooter className="flex flex-wrap items-center justify-between gap-3 border-t border-hairline pt-[14px] sm:justify-between">
            <span className="text-[11.5px] text-ink-muted">
              {encryptedSelected ? '请妥善保管口令，导入时需要使用。' : '分享前请检查模型地址是否包含内部域名。'}
            </span>
            <div className="flex items-center gap-2">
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
                <span>
                  {busy
                    ? '正在导出…'
                    : encryptedSelected
                      ? '生成加密备份 (.mc-settings.json)'
                      : '导出脱敏配置'}
                </span>
              </Button>
            </div>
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

/**
 * Figma Screen K Panel 5: Atomic settings import preview modal
 * showing two-column diff ("将导入并生效项" vs "自动保留本机环境（不覆盖）").
 */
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
        className="max-h-[90vh] max-w-[560px] gap-4 overflow-y-auto rounded-[18px] p-6"
      >
        <DialogHeader className="text-left">
          <div className="flex flex-wrap items-center justify-between gap-2 pr-6">
            <DialogTitle className="min-w-0 break-all text-lg font-semibold leading-6 text-ink-primary">
              确认导入系统配置{pending?.fileName ? `（${pending.fileName}）` : ''}
            </DialogTitle>
            {pending ? (
              <span
                data-testid="import-secrets-badge"
                className={cn(
                  'inline-flex shrink-0 items-center gap-1 rounded-[5px] px-[8px] py-[2px] text-[11px] font-medium leading-[16px]',
                  pending.preview.includesSecrets
                    ? 'bg-success-soft text-status-success'
                    : 'bg-subtle text-ink-secondary',
                )}
              >
                {pending.preview.includesSecrets
                  ? '✓ 含加密 API 密钥 · AES-256-GCM'
                  : '仅基础配置（不含密钥）'}
              </span>
            ) : null}
          </div>
          {pending ? (
            <DialogDescription className="text-[12px] text-ink-muted">
              版本 v{pending.preview.appVersion} · 导出于{' '}
              {formatExportTimestamp(pending.preview.exportedAt)}
            </DialogDescription>
          ) : null}
        </DialogHeader>

        {pending ? (
          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-[16px]">
            {/* Screen K Panel 5: Two-Column Apply vs Preserve Comparison */}
            <div className="grid grid-cols-1 gap-[12px] sm:grid-cols-2">
              <div className="rounded-[10px] border border-callout-border/60 bg-callout p-[14px]">
                <div className="text-[12.5px] font-bold leading-[18px] text-brand dark:text-brand-hover">
                  将导入并生效项
                </div>
                <ul className="mt-[8px] space-y-[5px] text-[12px] leading-[18px] text-ink-secondary">
                  <li>
                    · 语音识别：{pending.preview.asrProvider} / {pending.preview.asrEngine}
                  </li>
                  <li>
                    · 主模型：{pending.preview.primaryLlmName}
                    {pending.preview.primaryLlmModel
                      ? ` (${pending.preview.primaryLlmModel})`
                      : ''}{' '}
                    · 共 {pending.preview.llmProfileCount} 项
                  </li>
                  <li>
                    · 向量与偏好：{pending.preview.embeddingModel || pending.preview.embeddingProvider} ·{' '}
                    {VERBOSITY_LABELS[pending.preview.verbosity] ?? pending.preview.verbosity} ·{' '}
                    {THEME_LABELS[pending.preview.theme] ?? pending.preview.theme}
                  </li>
                </ul>
              </div>

              <div className="rounded-[10px] border border-hairline bg-canvas p-[14px]">
                <div className="text-[12.5px] font-bold leading-[18px] text-ink-primary">
                  自动保留本机环境（不覆盖）
                </div>
                <ul className="mt-[8px] space-y-[5px] text-[12px] leading-[18px] text-ink-secondary">
                  <li>· 本电脑 WASAPI 扬声器与麦克风设备 ID</li>
                  <li>· 本电脑网络策略与系统代理密码</li>
                  <li>
                    ·{' '}
                    {pending.preview.includesSecrets
                      ? '解密密钥重新经本机系统加密落盘'
                      : '不清除本机已保存的现有 API 密钥'}
                  </li>
                </ul>
              </div>
            </div>

            {pending.preview.includesSecrets ? (
              <div>
                <label
                  htmlFor="import-passphrase-input"
                  className="block text-[12.5px] font-medium text-ink-primary"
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
                  className="mt-1.5 h-[38px]"
                />
              </div>
            ) : null}

            {displayError ? (
              <div
                role="alert"
                data-testid="import-error-alert"
                className="flex items-start gap-2 rounded-[8px] border border-status-danger/30 bg-danger-soft px-3 py-2.5 text-xs text-rose-700 dark:text-rose-300"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-status-danger" />
                <span>{displayError}</span>
              </div>
            ) : null}

            <DialogFooter className="flex flex-wrap items-center justify-between gap-3 border-t border-hairline pt-[14px] sm:justify-between">
              <span className="text-[11.5px] text-ink-muted">
                导入失败时会恢复原配置。
              </span>
              <div className="flex items-center gap-2">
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
                  <span>{busy ? '正在导入并应用…' : '确认导入'}</span>
                </Button>
              </div>
            </DialogFooter>
          </form>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
