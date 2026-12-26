import { CircleCheck } from 'lucide-react';
import type { ThemeMode } from '../../stores/themeStore';
import { Badge, Switch } from '../ui';
import { GlobalShortcutsCard } from './GlobalShortcutsCard';
import {
  SettingsGroup,
  SettingsKeyCap,
  SettingsPageHeader,
  SettingsRow,
  SettingsSurface,
} from './SettingsSectionLayout';

const THEME_OPTIONS: ReadonlyArray<{
  value: ThemeMode;
  label: string;
}> = [
    {
      value: 'light',
      label: '浅色',
    },
    {
      value: 'dark',
      label: '深色',
    },
    {
      value: 'system',
      label: '跟随系统',
    },
  ];

const IN_APP_SHORTCUTS: ReadonlyArray<{
  keys: string[];
  action: string;
  scope: string;
}> = [
    { keys: ['Ctrl', 'K'], action: '打开命令面板（跳转页面 / 切换主题）', scope: '全局' },
    {
      keys: ['Ctrl', 'Shift', 'M'],
      action: '切换置顶悬浮窗（兼容别名）',
      scope: '全局',
    },
    {
      keys: ['Ctrl', 'Shift', 'Q'],
      action: '聚焦会中追问输入框（兼容别名）',
      scope: '实时会议',
    },
    { keys: ['Esc'], action: '逐层关闭弹窗、抽屉或退出全屏', scope: '实时会议' },
  ];

export interface AppearanceSettingsPanelProps {
  theme: ThemeMode;
  sidebarCollapsed: boolean;
  onChangeTheme: (theme: ThemeMode) => void;
  onChangeSidebarCollapsed: (collapsed: boolean) => void;
}

export function AppearanceSettingsPanel({
  theme,
  sidebarCollapsed,
  onChangeTheme,
  onChangeSidebarCollapsed,
}: AppearanceSettingsPanelProps) {
  return (
    <div className="space-y-4" data-testid="settings-panel-appearance">
      <SettingsPageHeader
        title="外观与快捷键"
        description="主窗口和悬浮窗共用主题。点击快捷键组合可重新录入。"
      />

      <SettingsSurface>
        {/* Group 1: 界面外观 */}
        <SettingsGroup title="主题模式">
          <div role="group" aria-label="外观主题模式" className="grid grid-cols-3 gap-3">
            {THEME_OPTIONS.map(({ value, label }) => (
              <button type="button" key={value} data-testid={`settings-theme-${value}`}
                aria-pressed={theme === value} onClick={() => onChangeTheme(value)}
                className="rounded-xl border border-hairline bg-subtle p-2.5 hover:border-brand/50 aria-pressed:border-brand aria-pressed:bg-brand-soft aria-pressed:text-brand">
                <span aria-hidden className="flex h-[70px] overflow-hidden rounded-md border border-hairline">
                  {(value === 'system' ? ['light', 'dark'] : [value]).map(mode => (
                    <span key={mode} className={`flex flex-1 ${mode === 'dark' ? 'bg-slate-800 text-slate-500' : 'bg-white text-slate-300'}`}>
                      <span className="w-1/4 bg-current/10 px-1.5 pt-3">
                        <span className="block h-1.5 rounded-full bg-blue-500" />
                        <span className="mt-1 block h-1.5 rounded-full bg-current" />
                        <span className="mt-1 block h-1.5 rounded-full bg-current" />
                      </span>
                      <span className="flex-1 px-3 pt-3">
                        <span className="mb-2 block h-2 w-1/3 rounded-full bg-slate-400" />
                        <span className="block h-1.5 rounded-full bg-current" />
                        <span className="mt-1 block h-1.5 rounded-full bg-current" />
                        <span className="mt-1 block h-1.5 w-2/3 rounded-full bg-current" />
                      </span>
                    </span>
                  ))}
                </span>
                <span className="mt-2 flex items-center justify-between px-1 text-[13px] font-medium">{label}{theme === value ? <CircleCheck size={16} /> : null}</span>
              </button>
            ))}
          </div>
          <div>
            <SettingsRow
              label="收起左侧主导航栏"
              description="折叠为紧凑图标栏，扩大主界面内容视野。"
              control={
                <Switch
                  data-testid="settings-sidebar-collapse-switch"
                  checked={sidebarCollapsed}
                  onCheckedChange={onChangeSidebarCollapsed}
                  aria-label="收起左侧主导航栏"
                />
              }
            />
          </div>
        </SettingsGroup>

        {/* Group 2: 全局快捷键（嵌入式渲染，零卡中卡） */}
        <GlobalShortcutsCard embedded />

        {/* Group 3: 应用内快捷键 */}
        <SettingsGroup title="应用内快捷键" contentClassName="mt-1">
          <div className="divide-y divide-hairline">
            {IN_APP_SHORTCUTS.map((sc) => (
              <div
                key={sc.action}
                className="flex flex-wrap items-center justify-between gap-3 py-2.5"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[13px] font-medium text-ink-primary">
                    {sc.action}
                  </span>
                  <Badge variant="default" size="sm">
                    {sc.scope}
                  </Badge>
                </div>
                <div className="flex shrink-0 items-center gap-1">
                  {sc.keys.map((k, idx) => (
                    <span key={k} className="inline-flex items-center gap-1">
                      {idx > 0 ? (
                        <span className="text-[11px] text-ink-muted">+</span>
                      ) : null}
                      <SettingsKeyCap>{k}</SettingsKeyCap>
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </SettingsGroup>
      </SettingsSurface>
    </div>
  );
}
