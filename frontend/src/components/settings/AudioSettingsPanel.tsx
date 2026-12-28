import { useState } from 'react';
import { AlertTriangle, RefreshCw, XCircle } from 'lucide-react';
import { toast } from 'sonner';
import { MockModeBadge } from '../MockModeBadge';
import type { LocalCoreApiClient } from '../../services/apiClient';
import type {
  AudioDeviceItem,
  AudioDevicesResponse,
  AudioSettings,
  SpeakerInfo,
} from '../../types/contract';
import { Button, Slider, Switch, cn, Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter } from '../ui';
import {
  SETTINGS_SELECT_CLASS,
  SettingsGroup,
  SettingsNoticeStrip,
  SettingsPageHeader,
  SettingsRow,
  SettingsSurface,
  SettingsTabs,
} from './SettingsSectionLayout';

export interface AudioSettingsPanelProps {
  apiClient: LocalCoreApiClient | null;
  canCallApi: boolean;
  audioSettings: AudioSettings;
  audioDevices: AudioDevicesResponse | null;
  loadingAudioDevices: boolean;
  audioDevicesError: string | null;
  outputDeviceOptions: ReadonlyArray<AudioDeviceItem>;
  inputDeviceOptions: ReadonlyArray<AudioDeviceItem>;
  hasCurrentOutputOption: boolean;
  hasCurrentInputOption: boolean;
  voiceprintSpeakers: ReadonlyArray<SpeakerInfo>;
  voiceprintLoading: boolean;
  voiceprintError: string | null;
  onRefreshAudioDevices: () => void;
  onUpdateAudio: (patch: Partial<AudioSettings>) => void;
  onRefreshVoiceprints: () => void;
}

export function AudioSettingsPanel({
  apiClient,
  canCallApi,
  audioSettings,
  audioDevices,
  loadingAudioDevices,
  audioDevicesError,
  outputDeviceOptions,
  inputDeviceOptions,
  hasCurrentOutputOption,
  hasCurrentInputOption,
  voiceprintSpeakers,
  voiceprintLoading,
  voiceprintError,
  onRefreshAudioDevices,
  onUpdateAudio,
  onRefreshVoiceprints,
}: AudioSettingsPanelProps) {
  const [tab, setTab] = useState<'devices' | 'voices'>('devices');
  const [clearing, setClearing] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  async function clearAll() {
    if (!apiClient || clearing) return;
    setClearing(true);
    try {
      const result = await apiClient.clearAllSpeakerVoiceprints();
      toast.success(`已清空 ${result.cleared_count} 个本地声纹档案`);
      setConfirmClear(false);
      onRefreshVoiceprints();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : String(error));
    } finally {
      setClearing(false);
    }
  }
  return (
    <div className="space-y-4" data-testid="settings-panel-audio">
      <SettingsPageHeader
        title="音频与采集"
        description="系统声音标为「他人」，麦克风标为「我」。默认不保存原始录音。"
        badge={
          audioDevices?.is_mock ? (
            <MockModeBadge compact label="模拟音频设备" />
          ) : null
        }
        actions={
          <Button
            variant="secondary"
            size="sm"
            data-testid="refresh-audio-devices-btn"
            disabled={!canCallApi || loadingAudioDevices}
            onClick={onRefreshAudioDevices}
          >
            <RefreshCw
              className={cn('h-3.5 w-3.5', loadingAudioDevices && 'animate-spin')}
            />
            <span>刷新设备</span>
          </Button>
        }
      />

      {audioDevices?.is_mock ? (
        <SettingsNoticeStrip
          data-testid="mock-audio-devices-notice"
          tone="warning"
          icon={<AlertTriangle className="h-3.5 w-3.5" />}
        >
          <span className="text-ink-primary">
            当前为模拟音频设备列表，未检测到真实音频硬件。请检查设备连接后刷新设备列表。
          </span>
        </SettingsNoticeStrip>
      ) : null}

      {audioDevicesError ? (
        <SettingsNoticeStrip
          tone="danger"
          role="alert"
          icon={<XCircle className="h-3.5 w-3.5" />}
        >
          <span className="text-ink-primary">
            获取音频设备列表失败：{audioDevicesError}
          </span>
        </SettingsNoticeStrip>
      ) : null}

      <SettingsTabs value={tab} label="音频设置" onChange={setTab}
        options={[['devices', '采集设备'], ['voices', '声纹与识别']]} />
      <div hidden={tab !== 'devices'}>
        <SettingsSurface>
          {/* Group 1: 采集设备 */}
          <SettingsGroup
            title="声音来源"
            contentClassName="mt-1"
          >
            <div className="divide-y divide-hairline">
              <SettingsRow
                htmlFor="audio-output-device"
                label="系统输出设备（他人）"
                description="采集会议中参会他人的播放声音。"
                control={
                  <select
                    id="audio-output-device"
                    value={audioSettings.output_device_id}
                    onChange={(e) =>
                      onUpdateAudio({ output_device_id: e.target.value })
                    }
                    className={cn(SETTINGS_SELECT_CLASS, 'sm:w-[320px]')}
                  >
                    {!hasCurrentOutputOption && audioSettings.output_device_id ? (
                      <option value={audioSettings.output_device_id}>
                        {audioSettings.output_device_id}（当前配置 / 未检测到）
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
                }
              />

              {audioDevices && !hasCurrentOutputOption && audioSettings.output_device_id && (
                <SettingsNoticeStrip tone="danger" role="alert" icon={<AlertTriangle size={16} />}>
                  所选输出设备已断开，请重新选择或刷新设备。
                </SettingsNoticeStrip>
              )}
              <SettingsRow
                htmlFor="audio-input-device"
                label="麦克风输入设备（我）"
                description="采集本人的发言声音。"
                control={
                  <select
                    id="audio-input-device"
                    value={audioSettings.input_device_id}
                    onChange={(e) =>
                      onUpdateAudio({ input_device_id: e.target.value })
                    }
                    className={cn(SETTINGS_SELECT_CLASS, 'sm:w-[320px]')}
                  >
                    {!hasCurrentInputOption && audioSettings.input_device_id ? (
                      <option value={audioSettings.input_device_id}>
                        {audioSettings.input_device_id}（当前配置 / 未检测到）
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
                }
              />

              {audioDevices && !hasCurrentInputOption && audioSettings.input_device_id && audioSettings.mic_enabled && (
                <SettingsNoticeStrip tone="danger" role="alert" icon={<AlertTriangle size={16} />}>
                  没有找到所选麦克风。请重新选择输入设备，或关闭麦克风后仅采集他人声音。
                </SettingsNoticeStrip>
              )}
              <SettingsRow
                label="默认开启麦克风"
                description="关闭后仅采集参会他人声音，会中也可在顶部控制条随时切换。"
                control={
                  <Switch
                    data-testid="settings-mic-enabled-switch"
                    checked={audioSettings.mic_enabled}
                    onCheckedChange={(checked) =>
                      onUpdateAudio({ mic_enabled: checked })
                    }
                    aria-label="启用麦克风采集通道"
                  />
                }
              />
            </div>
          </SettingsGroup>

          {/* Group 2: 多人声纹识别 */}
          <SettingsGroup
            title="多人声纹识别"
            description="仅在内存中暂存近期音频用于区分说话人；本地仅保存声纹特征，不保留录音。"
            contentClassName="mt-1"
          >
            <div className="divide-y divide-hairline">
              <SettingsRow
                label="自动区分不同发言人"
                description="开启后支持远端多人分离，改名后的发言人将自动记忆为跨会议角色。"
                control={
                  <Switch
                    data-testid="settings-remote-diarization-switch"
                    checked={audioSettings.remote_diarization_enabled !== false}
                    onCheckedChange={(checked) =>
                      onUpdateAudio({ remote_diarization_enabled: checked })
                    }
                    aria-label="启用远端多人声纹分离"
                  />
                }
              />

              <div className="flex items-center justify-between rounded-xl bg-subtle px-5 py-4">
                <span className="text-sm">{voiceprintError ? '无法加载本机声纹' : voiceprintLoading ? '正在读取声纹…' : `已记忆 ${voiceprintSpeakers.length} 位发言人`}</span>
                <Button variant="ghost" size="sm" className="text-brand" onClick={() => setTab('voices')}>管理声纹 →</Button>
              </div>
            </div>
          </SettingsGroup>
        </SettingsSurface>
      </div>
      <div hidden={tab !== 'voices'}>
        <SettingsSurface>
          <SettingsGroup title="本机声纹档案">
            <div className="flex flex-wrap items-center justify-between gap-2 pb-2">
              <span className="text-[12.5px] font-medium text-ink-primary">
                已记忆的发言人
              </span>
              <div className="flex items-center gap-3">
                <button
                  type="button"
                  data-testid="refresh-voiceprints-btn"
                  disabled={!canCallApi || voiceprintLoading}
                  onClick={onRefreshVoiceprints}
                  aria-label="刷新声纹库"
                  className="inline-flex items-center gap-1 text-[12px] text-ink-secondary transition-colors hover:text-ink-primary disabled:cursor-not-allowed disabled:opacity-40"
                >
                  <RefreshCw
                    className={cn(
                      'h-3 w-3',
                      voiceprintLoading && 'animate-spin',
                    )}
                  />
                  <span>刷新</span>
                </button>
                <button
                  type="button"
                  data-testid="clear-all-voiceprints-btn"
                  disabled={!canCallApi || clearing || voiceprintLoading || voiceprintSpeakers.length === 0}
                  onClick={() => setConfirmClear(true)}
                  className="text-[12px] font-medium text-status-danger transition-opacity hover:opacity-80 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  清空全部
                </button>
              </div>
            </div>

            {voiceprintError ? (
              <p className="pb-2 text-[12px] text-status-danger">
                {voiceprintError}
              </p>
            ) : null}

            <div
              className="divide-y divide-hairline"
              data-testid="voiceprint-speaker-list"
            >
              {voiceprintSpeakers.length === 0 ? (
                <p className="py-2.5 text-[12px] text-ink-muted">
                  暂无已记忆的发言人；在转写中将「他人 1」改名为真实姓名后会自动记忆。
                </p>
              ) : (
                voiceprintSpeakers.map((speaker) => (
                  <div
                    key={speaker.id}
                    data-testid={`voiceprint-speaker-${speaker.id}`}
                    className="flex items-center justify-between gap-4 py-2.5"
                  >
                    <div className="flex min-w-0 items-center gap-2.5">
                      <span
                        className="h-[7px] w-[7px] shrink-0 rounded-full"
                        style={{
                          backgroundColor:
                            speaker.color || 'var(--speaker-teal)',
                        }}
                        aria-hidden="true"
                      />
                      <span className="truncate text-[13px] font-medium text-ink-primary">
                        {speaker.name}
                      </span>
                      <span className="tabular-nums-strict truncate text-[12px] text-ink-muted">
                        {(speaker.sample_duration_ms ?? 0) / 1000 > 0
                          ? `已采集 ${Math.round((speaker.sample_duration_ms ?? 0) / 1000)} 秒`
                          : '已记忆'}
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
                            onRefreshVoiceprints();
                          })
                          .catch((err) =>
                            toast.error(
                              err instanceof Error
                                ? err.message
                                : String(err),
                            ),
                          );
                      }}
                      className="shrink-0 text-[12px] text-ink-secondary transition-colors hover:text-status-danger disabled:opacity-40"
                    >
                      移除
                    </button>
                  </div>
                ))
              )}
            </div>
          </SettingsGroup>
          {/* Group 3: 识别精度与断句 */}
          <SettingsGroup title="识别精度与断句" contentClassName="mt-1">
            <div className="divide-y divide-hairline">
              <SettingsRow
                label="声纹匹配灵敏度"
                description="数值越高越不易误认，新角色可能更易拆分；默认 0.54。"
                control={
                  <div className="flex items-center gap-3">
                    <Slider
                      aria-label="声纹匹配阈值"
                      className="w-[180px] sm:w-[220px]"
                      min={0.4}
                      max={0.75}
                      step={0.01}
                      value={[
                        Number(audioSettings.diarization_match_threshold ?? 0.54),
                      ]}
                      onValueChange={([value]) =>
                        onUpdateAudio({
                          diarization_match_threshold: Number(value.toFixed(2)),
                        })
                      }
                    />
                    <span className="tabular-nums-strict w-[52px] text-right text-[12.5px] font-medium text-ink-primary">
                      {Number(
                        audioSettings.diarization_match_threshold ?? 0.54,
                      ).toFixed(2)}
                    </span>
                  </div>
                }
              />

              <SettingsRow
                label="停顿断句时长"
                description="越短越易在接话处切分；默认 500 ms（百炼实时识别生效）。"
                control={
                  <div className="flex items-center gap-3">
                    <Slider
                      aria-label="ASR 断句静音时长"
                      className="w-[180px] sm:w-[220px]"
                      min={250}
                      max={1200}
                      step={50}
                      value={[
                        Number(audioSettings.asr_max_sentence_silence_ms ?? 500),
                      ]}
                      onValueChange={([value]) =>
                        onUpdateAudio({
                          asr_max_sentence_silence_ms: Math.round(value),
                        })
                      }
                    />
                    <span className="tabular-nums-strict w-[52px] text-right text-[12.5px] font-medium text-ink-primary">
                      {Number(audioSettings.asr_max_sentence_silence_ms ?? 500)} ms
                    </span>
                  </div>
                }
              />
            </div>
          </SettingsGroup>
        </SettingsSurface>
      </div>
      <Dialog open={confirmClear} onOpenChange={open => { if (!clearing) setConfirmClear(open); }}>
        <DialogContent className="max-h-[88vh] max-w-[510px] overflow-y-auto rounded-2xl p-6">
          <DialogHeader>
            <DialogTitle>清空全部声纹档案？</DialogTitle>
            <DialogDescription>本机会删除以下 {voiceprintSpeakers.length} 位发言人的声纹特征，之后需要重新记忆。此操作无法撤销。</DialogDescription>
          </DialogHeader>
          <div className="max-h-[28vh] overflow-y-auto rounded-xl bg-subtle p-4 text-sm">{voiceprintSpeakers.map(speaker => speaker.name).join('、')}</div>
          <DialogFooter>
            <Button disabled={clearing} onClick={() => setConfirmClear(false)}>取消</Button>
            <Button data-testid="confirm-clear-voiceprints-btn" variant="danger" disabled={!apiClient || clearing || voiceprintLoading || !voiceprintSpeakers.length} onClick={() => void clearAll()}>{clearing ? '正在清空…' : '确认清空全部声纹'}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
