import type { ExplainSettings, ExplainVerbosity } from '../../types/contract';
import { Slider, Switch } from '../ui';
import {
  SettingsGroup,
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
  explainSettings: ExplainSettings;
  onUpdateExplain: (patch: Partial<ExplainSettings>) => void;
}

export function ExplainSettingsPanel({
  explainSettings,
  onUpdateExplain,
}: ExplainSettingsPanelProps) {

  return (
    <div className="space-y-4" data-testid="settings-panel-explain">
      <SettingsPageHeader
        title="解释与分段"
        description="设置实时解释的触发方式和阅读详略。会议中可随时切换详略档位。"
      />

      <SettingsSurface>
        {/* Group 1: 触发方式（先决定何时触发，再调详略与阈值） */}
        <SettingsGroup title="触发方式" contentClassName="mt-1">
          <div className="divide-y divide-hairline">
            <SettingsRow
              label="自动生成人话解释"
              description="默认关闭。开启后按停顿与字数自动解读，关闭时请点击「立即解释」。"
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
              description="默认仅解释参会他人发言，开启后也会解读麦克风内容。"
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
          </div>
        </SettingsGroup>

        {/* Group 2: 解释详略 */}
        <SettingsGroup title="解释详略">
          <div role="group" aria-label="默认解释详略档位" className="grid grid-cols-3 gap-3">
            {VERBOSITY_OPTIONS.map(({ value, label, desc }) => (
              <button key={value} data-testid={`settings-verbosity-${value}`}
                className="group flex items-start gap-2.5 rounded-xl border border-hairline p-4 text-left hover:border-brand/50 aria-pressed:border-brand aria-pressed:bg-brand-soft"
                type="button" aria-pressed={explainSettings.verbosity === value} onClick={() => onUpdateExplain({ verbosity: value })}>
                <span className="mt-1 h-4 w-4 shrink-0 rounded-full border border-ink-muted bg-surface group-aria-pressed:border-[5px] group-aria-pressed:border-brand" />
                <span><strong className="text-sm font-semibold group-aria-pressed:text-brand">{label}</strong>
                  <span className="mt-1 block text-[13px] leading-5 text-ink-secondary">{desc}</span>
                </span>
              </button>
            ))}
          </div>
        </SettingsGroup>

        {/* Group 3: 分段触发阈值 */}
        <SettingsGroup title="分段触发阈值" contentClassName="mt-1">
          <div className="divide-y divide-hairline">
            <SettingsRow
              label="发言停顿切分"
              description="连续静音超过该时长后结束当前段。"
              control={
                <div className="flex items-center gap-3">
                  <Slider
                    aria-label="停顿切分阈值"
                    className="w-[180px] sm:w-[220px]"
                    min={0.5}
                    max={10}
                    step={0.5}
                    value={[explainSettings.pause_seconds]}
                    onValueChange={([val]) =>
                      onUpdateExplain({ pause_seconds: Number(val.toFixed(1)) })
                    }
                  />
                  <span className="tabular-nums-strict w-[52px] text-right text-[12.5px] font-medium text-ink-primary">
                    {explainSettings.pause_seconds.toFixed(1)} 秒
                  </span>
                </div>
              }
            />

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
        </SettingsGroup>
      </SettingsSurface>
    </div>
  );
}
