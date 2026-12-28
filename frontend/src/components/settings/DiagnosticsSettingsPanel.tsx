import {
  CheckCircle2,
  Download,
  FolderOpen,
  Loader2,
  RefreshCw,
  Trash2,
  XCircle,
} from 'lucide-react';
import {
  DataSendScopeList,
  DataSendTargetSummaryList,
  classifyServiceConfiguration,
  serviceConfigurationKindLabel,
} from '../meeting/PrivacyConsentModal';
import type { AppStatusSnapshot, BackendConnectionInfo } from '../../types/bridge';
import type { AppSettings } from '../../types/contract';
import { Badge, Button, cn, Dialog, DialogContent, DialogHeader, DialogDescription, DialogTitle, DialogFooter } from '../ui';
import {
  SettingsGroup,
  SettingsKeyValueRow,
  SettingsNoticeStrip,
  SettingsPageHeader,
  SettingsRow,
  SettingsSurface,
} from './SettingsSectionLayout';

export interface DiagnosticsUpdateStateSnapshot {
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

export type DiagnosticsTab = 'safety' | 'scope' | 'updates';

export interface DiagnosticsSettingsPanelProps {
  page: DiagnosticsTab;
  onPageChange: (page: DiagnosticsTab) => void;
  settings: AppSettings;
  connection: BackendConnectionInfo | null;
  appStatus: AppStatusSnapshot | null;
  wsState: string;
  bridgeAvailable: boolean;
  hasBridge: boolean;
  hasApiClient: boolean;
  canOpenLogsDir: boolean;
  canCheckUpdates: boolean;
  encryptionEnabled: boolean;
  restartingEngine: boolean;
  confirmClearAll: boolean;
  clearingAllSecrets: boolean;
  openingLogsDir: boolean;
  exportingDiagnostics: boolean;
  diagnosticsExportStatus: {
    kind: 'success' | 'error';
    message: string;
  } | null;
  updateState: DiagnosticsUpdateStateSnapshot | null;
  checkingUpdate: boolean;
  onRestartEngine: () => void;
  onOpenLogsDirectory: () => void;
  onExportDiagnostics: () => void;
  onSetConfirmClearAll: (confirm: boolean) => void;
  onClearAllSecrets: () => void;
  onCheckForUpdates: () => void;
  onInstallUpdateNow: () => void;
  onDeferUpdateInstall: () => void;
}

function formatRealtimeChannelState(state: string): string {
  switch (state) {
    case 'connected':
      return '已连接';
    case 'connecting':
    case 'reconnecting':
      return '连接中';
    case 'disconnected':
      return '未连接';
    default:
      return state;
  }
}

function formatManagedMode(mode?: string): string {
  switch (mode) {
    case 'managed':
      return '桌面托管';
    case 'external':
      return '外部连接';
    case 'preview':
      return '浏览器预览';
    default:
      return mode || '未接入桌面桥接';
  }
}

export function DiagnosticsSettingsPanel({
  page,
  onPageChange,
  settings,
  connection,
  appStatus,
  wsState,
  bridgeAvailable,
  hasBridge,
  hasApiClient,
  canOpenLogsDir,
  canCheckUpdates,
  encryptionEnabled,
  restartingEngine,
  confirmClearAll,
  clearingAllSecrets,
  openingLogsDir,
  exportingDiagnostics,
  diagnosticsExportStatus,
  updateState,
  checkingUpdate,
  onRestartEngine,
  onOpenLogsDirectory,
  onExportDiagnostics,
  onSetConfirmClearAll,
  onClearAllSecrets,
  onCheckForUpdates,
  onInstallUpdateNow,
  onDeferUpdateInstall,
}: DiagnosticsSettingsPanelProps) {
  const versionText = connection?.version ?? appStatus?.version;

  return (
    <div className="space-y-4" data-testid="settings-panel-diagnostics">
      <SettingsPageHeader
        title="系统诊断与安全"
        description="查看引擎运行状态、日志诊断、本机密钥与数据发送范围"
      />

      {page !== 'safety' && (
        <Button variant="secondary" size="sm" onClick={() => onPageChange('safety')}>
          返回运行与安全
        </Button>
      )}
      <div hidden={page !== 'safety'}>
        <SettingsSurface className="ling-settings-list ling-diagnostics-list">
          {/* Group 1: 引擎运行状态 */}
          <SettingsGroup
            title="引擎运行状态"
            description={`${formatManagedMode(connection?.mode ?? appStatus?.mode)} · 仅限本机回环访问`}
            actions={
              <Button
                variant="secondary"
                size="sm"
                data-testid="settings-restart-backend-btn"
                disabled={!bridgeAvailable || restartingEngine}
                onClick={onRestartEngine}
              >
                <RefreshCw
                  className={cn('h-3.5 w-3.5', restartingEngine && 'animate-spin')}
                />
                <span>{restartingEngine ? '重启中…' : '重启本地引擎'}</span>
              </Button>
            }
            contentClassName="mt-2"
          >
            <dl className="ling-diagnostics-facts">
              <SettingsKeyValueRow
                label="服务地址"
                value={connection?.baseUrl ?? '未连接'}
                mono
              />
              <SettingsKeyValueRow
                label="引擎版本"
                value={versionText ? `v${versionText}` : '—'}
                mono
              />
              <SettingsKeyValueRow
                label="实时通道"
                value={formatRealtimeChannelState(wsState)}
              />
              <SettingsKeyValueRow
                label="密钥保护"
                value={encryptionEnabled ? 'Windows DPAPI' : '安全存储未就绪'}
              />
            </dl>
          </SettingsGroup>

          {/* 本机密钥安全 */}
          <SettingsGroup
            title="本机密钥安全"
            badge={
              <Badge
                variant={encryptionEnabled ? 'success' : 'warning'}
                size="sm"
                shape="pill"
              >
                {encryptionEnabled ? '加密存储已就绪' : '安全存储未就绪（只读）'}
              </Badge>
            }
            description={
              <>
                所有 API Key 与 SecretKey 经{' '}
                <code className="rounded bg-subtle px-1 py-0.5 font-mono text-[11px] text-ink-primary">
                  safeStorage
                </code>
                （Windows DPAPI）加密保存于本机，不留存明文。
              </>
            }
            contentClassName="mt-1"
          >
            <details className="ling-settings-more">
              <summary>密钥管理与数据目录</summary>
              <dl className="divide-y divide-hairline">
                <SettingsKeyValueRow
                  label="本地数据目录"
                  value={appStatus?.dataDir || '—'}
                  title={appStatus?.dataDir || undefined}
                  mono
                />
                <SettingsKeyValueRow
                  label="已加密配置项"
                  value={`ASR：${settings.asr.has_credentials ? '已配置' : '未配置'} · LLM：${settings.llm.profiles.filter((p) => p.has_api_key).length} 个 · Embedding：${settings.embedding.has_api_key ? '已配置' : '未配置'}`}
                />
              </dl>

              <div className="mt-2 border-t border-hairline">
                <SettingsRow
                  className="pb-0"
                  label="清除全部密钥"
                  description="交接设备或重置凭证时，可一键清空本机保存的全部密钥。"
                  control={
                    <Button
                      variant="danger-soft"
                      size="sm"
                      data-testid="clear-all-secrets-btn"
                      disabled={!hasBridge}
                      onClick={() => onSetConfirmClearAll(true)}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                      <span>清除全部加密密钥</span>
                    </Button>
                  }
                />
              </div>
            </details>
          </SettingsGroup>
          <SettingsRow
            label="数据发送范围"
            description="核对分块、热词、上下文和主备模型的数据去向。"
            control={<Button size="sm" variant="secondary" onClick={() => onPageChange('scope')}>查看详情</Button>}
          />
          <SettingsRow label="发送给语音识别服务" description="会议音频、术语表与关联文档标题和章节中的热词。" control={null} />
          <SettingsRow label="发送给大模型" description="解释与纪要可能使用备用模型。查历史有有效命中时才交给回答模型，不自动切换备用。" control={null} />
          <SettingsRow label="发送给向量服务" description="文档分块和检索用的查询文本。" control={null} />
          {/* 日志、诊断包与客户端更新 */}
          <SettingsGroup
            data-testid="diagnostics-export-card"
            title="日志与诊断包 · 客户端更新"
            description="日志按天保留 7 天（上限 50 MB）；诊断包仅含环境、设置快照与最近日志，不含音频、转写、知识库正文与密钥。"
            actions={
              <>
                <Button
                  variant="secondary"
                  size="sm"
                  data-testid="open-logs-dir-btn"
                  disabled={!canOpenLogsDir || openingLogsDir}
                  title={
                    canOpenLogsDir
                      ? '在文件管理器中打开日志目录'
                      : '打开日志目录仅在桌面客户端中可用'
                  }
                  onClick={onOpenLogsDirectory}
                >
                  {openingLogsDir ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <FolderOpen className="h-3.5 w-3.5" />
                  )}
                  <span>打开日志目录</span>
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  data-testid="export-diagnostics-btn"
                  disabled={!hasApiClient || exportingDiagnostics}
                  title={
                    hasApiClient
                      ? '导出脱敏诊断包（zip）'
                      : '本地引擎尚未就绪，稍后即可导出'
                  }
                  onClick={onExportDiagnostics}
                >
                  {exportingDiagnostics ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Download className="h-3.5 w-3.5" />
                  )}
                  <span>{exportingDiagnostics ? '正在生成…' : '导出诊断包'}</span>
                </Button>
                <Button size="sm" variant="secondary" onClick={() => onPageChange('updates')}>
                  {updateState?.phase === 'downloaded' ? '更新已就绪' : '查看更新'}
                </Button>
              </>
            }
            contentClassName={diagnosticsExportStatus ? 'mt-3' : 'mt-0'}
          >
            {diagnosticsExportStatus ? (
              <SettingsNoticeStrip
                data-testid="export-diagnostics-status"
                role="status"
                tone={diagnosticsExportStatus.kind === 'success' ? 'success' : 'danger'}
                icon={
                  diagnosticsExportStatus.kind === 'success' ? (
                    <CheckCircle2 className="h-4 w-4" />
                  ) : (
                    <XCircle className="h-4 w-4" />
                  )
                }
              >
                <span className="break-all text-ink-primary">
                  {diagnosticsExportStatus.message}
                </span>
              </SettingsNoticeStrip>
            ) : null}
          </SettingsGroup>

        </SettingsSurface>
      </div>
      <Dialog open={confirmClearAll} onOpenChange={next => { if (!clearingAllSecrets) onSetConfirmClearAll(next); }}>
        <DialogContent className="max-h-[88vh] max-w-[510px] overflow-y-auto rounded-2xl p-6">
          <DialogHeader>
            <DialogTitle>清除全部加密密钥？</DialogTitle>
            <DialogDescription>重新配置前，依赖这些密钥的服务将无法使用。会议记录和知识库文件会保留在本机。</DialogDescription>
          </DialogHeader>
          <dl className="divide-y divide-hairline rounded-xl border border-hairline px-4">
            <SettingsKeyValueRow label="语音识别" value={settings.asr.has_credentials ? settings.asr.provider : '未配置'} />
            <SettingsKeyValueRow label="解释大模型" value={settings.llm.profiles.filter(p => p.has_api_key).map(p => p.name).join('、') || '未配置'} />
            <SettingsKeyValueRow label="知识库向量化" value={settings.embedding.has_api_key ? settings.embedding.model : '未配置'} />
          </dl>
          <DialogFooter>
            <Button disabled={clearingAllSecrets} onClick={() => onSetConfirmClearAll(false)}>取消</Button>
            <Button variant="danger" data-testid="confirm-clear-all-secrets-btn" disabled={!hasBridge || clearingAllSecrets} onClick={onClearAllSecrets}>
              {clearingAllSecrets ? <Loader2 size={16} className="animate-spin" /> : <Trash2 size={16} />}确认清除全部密钥
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <div hidden={page !== 'scope'} className="rounded-2xl border border-hairline bg-surface">
        <SettingsGroup
          id="settings-data-scope"
          data-testid="settings-data-send-scope"
          title="数据发送范围"
          badge={
            <Badge variant="default" size="sm" shape="pill">
              当前配置：{serviceConfigurationKindLabel(classifyServiceConfiguration(settings))}
            </Badge>
          }
          description="本地保存不等于本地处理；以下内容会按「模型与服务商」当前配置发送至对应目标。"
        >
          <div className="space-y-3">
            <DataSendTargetSummaryList
              settings={settings}
              testIdPrefix="settings-target"
              variant="rows"
            />
            <DataSendScopeList
              settings={settings}
              mode="all"
              testIdPrefix="settings-send-scope"
              variant="rows"
            />
            <p className="border-t border-hairline pt-2.5 text-[11.5px] leading-[17px] text-ink-muted">
              热词仅发送术语与标题级词条，不发送文档正文；文档分块、证据等其他链路仍会发送正文。
            </p>
          </div>
        </SettingsGroup>

      </div>
      <div hidden={page !== 'updates'} className="rounded-2xl border border-hairline bg-surface">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-hairline p-5">
          <div><h3 className="font-semibold">Meeting Copilot {updateState?.currentVersion ?? appStatus?.version}</h3>
            <p className="mt-1 text-[13px] text-ink-secondary">Windows · x64</p>
          </div>
          {updateState?.phase === 'disabled' ? <Badge variant="warning">未配置更新源</Badge> : null}
          {updateState?.availableVersion ? <Badge variant="brand">新版本 {updateState.availableVersion}</Badge> : null}
        </div>
        <SettingsGroup
          data-testid="update-card"
          title="客户端更新"
          description="未配置更新源时不会发起请求；下载校验完成后需手动确认安装，不会静默重启。"
          actions={
            <Button
              variant="secondary"
              size="sm"
              data-testid="check-update-btn"
              disabled={
                !canCheckUpdates ||
                checkingUpdate ||
                updateState?.phase === 'checking' ||
                updateState?.phase === 'downloading'
              }
              title={
                canCheckUpdates
                  ? '立即向更新源检查新版本'
                  : '检查更新仅在桌面客户端中可用'
              }
              onClick={onCheckForUpdates}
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
          }
          contentClassName="mt-2"
        >
          <p
            data-testid="update-status-text"
            role="status"
            className={cn(
              'text-[12.5px] leading-[18px]',
              updateState?.phase === 'error'
                ? 'text-status-danger'
                : 'text-ink-secondary',
            )}
          >
            {updateState?.message ?? '检查更新仅在桌面客户端中可用'}
          </p>

          {updateState?.phase === 'downloading' &&
            typeof updateState.progressPercent === 'number' ? (
            <div
              data-testid="update-download-progress"
              className="mt-2.5 h-1.5 w-full overflow-hidden rounded-full bg-subtle"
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
                  size="sm"
                  data-testid="install-update-now-btn"
                  disabled={updateState.installDeferred}
                  onClick={onInstallUpdateNow}
                >
                  <span>立即重启安装</span>
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  data-testid="install-update-later-btn"
                  disabled={updateState.installOnQuit}
                  onClick={onDeferUpdateInstall}
                >
                  <span>重启后安装</span>
                </Button>
              </div>
              {updateState.installDeferred ? (
                <p
                  data-testid="update-install-deferred"
                  className="text-[12px] text-status-warning"
                >
                  会议进行中，结束后再提示安装。
                </p>
              ) : null}
              {updateState.installOnQuit ? (
                <p
                  data-testid="update-install-on-quit"
                  className="text-[12px] text-status-success"
                >
                  已设置：下次退出并重启后安装。
                </p>
              ) : null}
            </div>
          ) : null}
        </SettingsGroup>
      </div>
    </div>
  );
}
