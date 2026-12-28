import type { ThemeMode } from '../../stores/themeStore';
import { Badge, Switch } from '../ui';
import { GlobalShortcutsCard } from './GlobalShortcutsCard';
import {
  SettingsGroup,
  SettingsKeyCap,
  SettingsPageHeader,
  SettingsRow,
  SettingsSegmented,
  SettingsSurface,
} from './SettingsSectionLayout';

const THEME_OPTIONS: ReadonlyArray<{
  value: ThemeMode;
  label: string;
  swatchClass: string;
}> = [
  {
    value: 'light',
    label: '浅色',
    swatchClass: 'border-border-soft bg-white',
  },
  {
    value: 'dark',
    label: '深色',
    swatchClass: 'border-border-soft bg-ink-primary dark:border-ink-muted dark:bg-canvas',
  },
  {
    value: 'system',
    label: '跟随系统',
    swatchClass: 'border-border-soft bg-gradient-to-br from-white to-ink-muted dark:border-ink-muted',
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
        description="调整界面明暗外观、侧栏布局与常用快捷键"
      />

      <SettingsSurface>
        {/* Group 1: 界面外观 */}
        <SettingsGroup title="界面外观" contentClassName="mt-1">
          <div className="divide-y divide-hairline">
            <SettingsRow
              label="主题模式"
              description="实时同步至主窗口与置顶悬浮窗。"
              control={
                <SettingsSegmented
                  ariaLabel="外观主题模式"
                  value={theme}
                  onChange={onChangeTheme}
                  options={THEME_OPTIONS.map((opt) => ({
                    value: opt.value,
                    testId: `settings-theme-${opt.value}`,
                    label: (
                      <>
                        <span
                          className={`inline-block h-[10px] w-[10px] shrink-0 rounded-full border ${opt.swatchClass}`}
                          aria-hidden="true"
                        />
                        <span>{opt.label}</span>
                      </>
                    ),
                  }))}
                />
              }
            />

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
