import { Command } from 'cmdk';
import {
  BarChart3,
  BookOpen,
  History,
  Mic,
  Monitor,
  Moon,
  PanelLeft,
  PictureInPicture2,
  Settings,
  Sun,
} from 'lucide-react';
import iconSearch from '../assets/figma/icon-search.svg';
import { type ThemeMode, useThemeStore } from '../stores/themeStore';
import type { NavTab } from './Sidebar';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  cn,
} from './ui';

export interface CommandPaletteProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSelectTab: (tab: NavTab) => void;
  onToggleFloatingWindow: () => void;
}

const ITEM_CLASS =
  'flex cursor-pointer items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-sm text-ink-primary outline-none transition-colors aria-selected:bg-brand-soft aria-selected:text-brand dark:aria-selected:text-brand-hover data-[selected=true]:bg-brand-soft data-[selected=true]:text-brand dark:data-[selected=true]:text-brand-hover';

export function CommandPalette({
  open,
  onOpenChange,
  onSelectTab,
  onToggleFloatingWindow,
}: CommandPaletteProps) {
  const theme = useThemeStore((s) => s.theme);
  const setTheme = useThemeStore((s) => s.setTheme);
  const sidebarCollapsed = useThemeStore((s) => s.sidebarCollapsed);
  const toggleSidebar = useThemeStore((s) => s.toggleSidebar);

  const runAction = (fn: () => void) => {
    fn();
    onOpenChange(false);
  };

  const handleSelectTheme = (mode: ThemeMode) => {
    runAction(() => setTheme(mode));
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        hideCloseButton
        data-testid="command-palette-dialog"
        className="max-w-[540px] gap-0 overflow-hidden rounded-2xl border border-border-soft p-0 shadow-modal"
      >
        <DialogTitle className="sr-only">全局命令面板</DialogTitle>
        <DialogDescription className="sr-only">
          快速跳转页面、切换主题或执行工作区快捷操作
        </DialogDescription>

        <Command
          label="全局命令面板"
          className="flex w-full flex-col bg-surface text-ink-primary"
        >
          <div className="flex items-center gap-2.5 border-b border-hairline px-4">
            <img src={iconSearch} alt="" width={15} height={15} />
            <Command.Input
              data-testid="command-palette-input"
              placeholder="输入页面名称、主题或快捷操作..."
              className="h-12 w-full bg-transparent text-sm text-ink-primary outline-none placeholder:text-ink-muted"
            />
            <kbd className="shrink-0 rounded-md border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] font-medium text-ink-muted">
              ESC
            </kbd>
          </div>

          <Command.List className="max-h-[340px] overflow-y-auto p-2">
            <Command.Empty className="py-8 text-center text-xs text-ink-muted">
              未找到匹配的页面或操作
            </Command.Empty>

            <Command.Group
              heading="页面导航"
              className="[&_[cmdk-group-heading]]:px-2.5 [&_[cmdk-group-heading]]:py-1.5 [&_[cmdk-group-heading]]:text-[11px] [&_[cmdk-group-heading]]:font-medium [&_[cmdk-group-heading]]:text-ink-muted"
            >
              <Command.Item
                value="实时会议 meeting 录音 转写 解释"
                data-testid="cmd-nav-meeting"
                onSelect={() => runAction(() => onSelectTab('meeting'))}
                className={ITEM_CLASS}
              >
                <span className="flex items-center gap-2.5">
                  <Mic className="h-4 w-4 text-ink-muted" />
                  <span>实时会议</span>
                </span>
                <span className="text-xs text-ink-muted">工作台</span>
              </Command.Item>

              <Command.Item
                value="知识库 knowledge kb 文档 术语"
                data-testid="cmd-nav-knowledge"
                onSelect={() => runAction(() => onSelectTab('knowledge'))}
                className={ITEM_CLASS}
              >
                <span className="flex items-center gap-2.5">
                  <BookOpen className="h-4 w-4 text-ink-muted" />
                  <span>知识库</span>
                </span>
                <span className="text-xs text-ink-muted">文档与术语</span>
              </Command.Item>

              <Command.Item
                value="历史纪要 history 历史会议 纪要 搜索"
                data-testid="cmd-nav-history"
                onSelect={() => runAction(() => onSelectTab('history'))}
                className={ITEM_CLASS}
              >
                <span className="flex items-center gap-2.5">
                  <History className="h-4 w-4 text-ink-muted" />
                  <span>历史纪要</span>
                </span>
                <span className="text-xs text-ink-muted">检索与导出</span>
              </Command.Item>

              <Command.Item
                value="用量统计 usage token 费用 统计"
                data-testid="cmd-nav-usage"
                onSelect={() => runAction(() => onSelectTab('usage'))}
                className={ITEM_CLASS}
              >
                <span className="flex items-center gap-2.5">
                  <BarChart3 className="h-4 w-4 text-ink-muted" />
                  <span>用量统计</span>
                </span>
                <span className="text-xs text-ink-muted">本机估算</span>
              </Command.Item>

              <Command.Item
                value="系统设置 settings 设置 模型 密钥 api"
                data-testid="cmd-nav-settings"
                onSelect={() => runAction(() => onSelectTab('settings'))}
                className={ITEM_CLASS}
              >
                <span className="flex items-center gap-2.5">
                  <Settings className="h-4 w-4 text-ink-muted" />
                  <span>系统设置</span>
                </span>
                <span className="text-xs text-ink-muted">服务商与偏好</span>
              </Command.Item>
            </Command.Group>

            <Command.Separator className="my-1.5 h-px bg-hairline" />

            <Command.Group
              heading="外观主题"
              className="[&_[cmdk-group-heading]]:px-2.5 [&_[cmdk-group-heading]]:py-1.5 [&_[cmdk-group-heading]]:text-[11px] [&_[cmdk-group-heading]]:font-medium [&_[cmdk-group-heading]]:text-ink-muted"
            >
              <Command.Item
                value="浅色模式 light 主题 亮色"
                data-testid="cmd-theme-light"
                onSelect={() => handleSelectTheme('light')}
                className={ITEM_CLASS}
              >
                <span className="flex items-center gap-2.5">
                  <Sun className="h-4 w-4 text-ink-muted" />
                  <span>浅色模式</span>
                </span>
                {theme === 'light' ? (
                  <span className="text-xs font-medium text-brand">当前</span>
                ) : null}
              </Command.Item>

              <Command.Item
                value="暗黑模式 dark 深色 夜间 主题"
                data-testid="cmd-theme-dark"
                onSelect={() => handleSelectTheme('dark')}
                className={ITEM_CLASS}
              >
                <span className="flex items-center gap-2.5">
                  <Moon className="h-4 w-4 text-ink-muted" />
                  <span>暗黑模式</span>
                </span>
                {theme === 'dark' ? (
                  <span className="text-xs font-medium text-brand dark:text-brand-hover">
                    当前
                  </span>
                ) : null}
              </Command.Item>

              <Command.Item
                value="跟随系统 system 自动 主题"
                data-testid="cmd-theme-system"
                onSelect={() => handleSelectTheme('system')}
                className={ITEM_CLASS}
              >
                <span className="flex items-center gap-2.5">
                  <Monitor className="h-4 w-4 text-ink-muted" />
                  <span>跟随系统</span>
                </span>
                {theme === 'system' ? (
                  <span className="text-xs font-medium text-brand dark:text-brand-hover">
                    当前
                  </span>
                ) : null}
              </Command.Item>
            </Command.Group>

            <Command.Separator className="my-1.5 h-px bg-hairline" />

            <Command.Group
              heading="工作区快捷操作"
              className="[&_[cmdk-group-heading]]:px-2.5 [&_[cmdk-group-heading]]:py-1.5 [&_[cmdk-group-heading]]:text-[11px] [&_[cmdk-group-heading]]:font-medium [&_[cmdk-group-heading]]:text-ink-muted"
            >
              <Command.Item
                value="切换侧边栏 sidebar 折叠 展开 导航"
                data-testid="cmd-toggle-sidebar"
                onSelect={() => runAction(toggleSidebar)}
                className={ITEM_CLASS}
              >
                <span className="flex items-center gap-2.5">
                  <PanelLeft className="h-4 w-4 text-ink-muted" />
                  <span>{sidebarCollapsed ? '展开侧边栏' : '收起侧边栏'}</span>
                </span>
              </Command.Item>

              <Command.Item
                value="切换置顶悬浮窗 floating overlay 悬浮窗"
                data-testid="cmd-toggle-floating"
                onSelect={() => runAction(onToggleFloatingWindow)}
                className={cn(ITEM_CLASS)}
              >
                <span className="flex items-center gap-2.5">
                  <PictureInPicture2 className="h-4 w-4 text-ink-muted" />
                  <span>切换置顶悬浮窗</span>
                </span>
                <kbd className="rounded border border-border-soft bg-subtle px-1.5 py-0.5 text-[10px] font-medium text-ink-muted">
                  Ctrl+Shift+M
                </kbd>
              </Command.Item>
            </Command.Group>
          </Command.List>
        </Command>
      </DialogContent>
    </Dialog>
  );
}
