import type { ReactNode } from 'react';
import type { ExplainSettings, ExplainVerbosity } from '../../types/contract';
import { Slider, Switch } from '../ui';
import {
  SETTINGS_SELECT_CLASS,
  SettingsPageHeader,
  SettingsRow,
  SettingsSurface,
} from './SettingsSectionLayout';

const VERBOSITY_OPTIONS: ReadonlyArray<{
  value: ExplainVerbosity;
  label: string;
  desc: string;
}> = [
  {
    value: 'concise',
    label: '简洁',
    desc: '只保留「他在说什么」与「你可以问」，适合高节奏会议快速扫读。',
  },
  {
    value: 'standard',
    label: '标准',
    desc: '完整输出复述、业务逻辑、历史需求关系与追问建议四部分。',
  },
  {
    value: 'detailed',
    label: '详细',
    desc: '进一步补充业务边界、角色流转与潜在风险提示。',
  },
];

export interface ExplainSettingsPanelProps {
  saveButton?: ReactNode;
  explainSettings: ExplainSettings;
  onUpdateExplain: (patch: Partial<ExplainSettings>) => void;
}

export function ExplainSettingsPanel({
  saveButton,
  explainSettings,
  onUpdateExplain,
}: ExplainSettingsPanelProps) {
  const activeVerbosity =
    VERBOSITY_OPTIONS.find((item) => item.value === explainSettings.verbosity) ??
    VERBOSITY_OPTIONS[1];

  // Imported settings can contain values between the usual half-second steps.
  const pauseOptions = Array.from({ length: 20 }, (_, i) => (i + 1) / 2);
  if (!pauseOptions.includes(explainSettings.pause_seconds)) {
    pauseOptions.push(explainSettings.pause_seconds);
    pauseOptions.sort((a, b) => a - b);
  }

  return (
    <div className="space-y-4" data-testid="settings-panel-explain">
      <SettingsPageHeader
        title="解释与分段"
        description="控制实时解释的触发方式、内容详略与分段节奏"
      />

      <SettingsSurface className="ling-settings-list">
        <SettingsRow
          label="自动生成人话解释"
          description="默认关闭，点击「立即解释」可手动触发。"
          control={
            <Switch
              data-testid="settings-auto-explain-switch"
              checked={Boolean(explainSettings.auto_explain)}
              onCheckedChange={(checked) =>
                onUpdateExplain({ auto_explain: checked })
              }
              aria-label="自动生成人话解释"
            />
          }
        />

        <SettingsRow
          label="同时解释我的发言"
          description="开启后也会解读麦克风内容。"
          control={
            <Switch
              data-testid="settings-explain-self-switch"
              checked={explainSettings.explain_self}
              onCheckedChange={(checked) =>
                onUpdateExplain({ explain_self: checked })
              }
              aria-label="同时解释我的发言"
            />
          }
        />
        <SettingsRow
          label="默认详略档位"
          description="可在会中调整。"
          control={
            <select
              className={SETTINGS_SELECT_CLASS}
              aria-label="默认解释详略档位"
              value={explainSettings.verbosity}
              title={activeVerbosity.desc}
              onChange={e => onUpdateExplain({ verbosity: e.target.value as ExplainVerbosity })}
            >
              {VERBOSITY_OPTIONS.map(item => (
                <option key={item.value} value={item.value} title={item.desc}>{item.label}</option>
              ))}
            </select>
          }
        />
        <SettingsRow
          label="发言停顿切分"
          description="连续静音超过该时长后开始新段落。"
          control={
            <select
              className={SETTINGS_SELECT_CLASS}
              aria-label="停顿切分阈值"
              value={explainSettings.pause_seconds}
              onChange={e => onUpdateExplain({ pause_seconds: Number(e.target.value) })}
            >
              {pauseOptions.map(seconds => (
                <option key={seconds} value={seconds}>{seconds.toFixed(1)} 秒</option>
              ))}
            </select>
          }
        />
      </SettingsSurface>
      <div className="flex flex-wrap items-start justify-between gap-2 px-px py-[3px]">
        <details className="ling-settings-more min-w-0 flex-1">
          <summary className="leading-9">更多分段设置 · 字数与时长</summary>
          <div className="divide-y divide-hairline">
            <SettingsRow
              label="单段最大字数"
              description="累计识别字数达到上限时自动切分。"
              control={
                <div className="flex items-center gap-3">
                  <Slider
                    aria-label="单段最大累计字数"
                    className="w-[180px] sm:w-[220px]"
                    min={30}
                    max={1000}
                    step={10}
                    value={[explainSettings.max_chars]}
                    onValueChange={([val]) =>
                      onUpdateExplain({ max_chars: Math.round(val) })
                    }
                  />
                  <span className="tabular-nums-strict w-[52px] text-right text-[12.5px] font-medium text-ink-primary">
                    {explainSettings.max_chars} 字
                  </span>
                </div>
              }
            />

            <SettingsRow
              label="单段最长时长"
              description="连续发言超过该时长时自动切分。"
              control={
                <div className="flex items-center gap-3">
                  <Slider
                    aria-label="单段最长累计时长"
                    className="w-[180px] sm:w-[220px]"
                    min={10}
                    max={300}
                    step={5}
                    value={[explainSettings.max_seconds]}
                    onValueChange={([val]) =>
                      onUpdateExplain({ max_seconds: Math.round(val) })
                    }
                  />
                  <span className="tabular-nums-strict w-[52px] text-right text-[12.5px] font-medium text-ink-primary">
                    {explainSettings.max_seconds} 秒
                  </span>
                </div>
              }
            />
          </div>
        </details>
        {saveButton}
      </div>
    </div>
  );
}
