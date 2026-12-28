import type { GlobalActionName } from '../types/bridge';
import { Command } from 'cmdk';
import { Command as CommandIcon } from 'lucide-react';
import { useThemeStore } from '../stores/themeStore';
import { NAV_TITLES, type NavTab } from './Sidebar';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from './ui';

export interface CommandPaletteProps {
  open: boolean;
  onMeetingCommand?: (action: GlobalActionName) => void;
  onOpenChange: (open: boolean) => void;
  onSelectTab: (tab: NavTab) => void;
  onToggleFloatingWindow: () => void;
  onOpenHelpCenter?: () => void;
  onOpenWelcome?: () => void;
}


const pages: Record<NavTab, string> = {
  meeting: '工作台 meeting 录音 转写 解释 Ctrl+1',
  knowledge: '管理 knowledge kb 文档 热词 检索 Ctrl+2',
  history: '复盘 history 历史会议 搜索 Ctrl+3',
  usage: 'usage token 费用 统计',
  settings: 'settings 模型 密钥 api',
};

export function CommandPalette({
  open,
  onOpenChange,
  onSelectTab,
  onToggleFloatingWindow,
  onMeetingCommand,
  onOpenHelpCenter,
  onOpenWelcome,
}: CommandPaletteProps) {
  const dark = useThemeStore((s) => s.resolvedTheme === 'dark');
  const setTheme = useThemeStore((s) => s.setTheme);
  const sidebarCollapsed = useThemeStore((s) => s.sidebarCollapsed);
  const toggleSidebar = useThemeStore((s) => s.toggleSidebar);

  const runAction = (fn: () => void) => {
    fn();
    onOpenChange(false);
  };

  const item = (id: string, label: string, action: () => void, hint = '', search = '') => (
    <Command.Item key={id} data-testid={'cmd-' + id} value={label + ' ' + search + ' ' + hint}
      className="flex h-[51px] cursor-pointer items-center justify-between border-b border-hairline text-sm text-ink-secondary outline-none hover:text-brand data-[selected=true]:text-brand"
      onSelect={() => runAction(action)}>
      {label}
      {hint && <kbd className="rounded border border-hairline px-1.5 font-sans text-xs leading-5 text-ink-muted">{hint}</kbd>}
    </Command.Item>
  );

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-testid="command-palette-dialog"
        className="gap-[14px] overflow-hidden border-0 [&>button]:right-[26px] [&>button]:top-[29px]">
        <DialogTitle className="flex h-[34px] items-center gap-2 text-xl font-semibold">
          <CommandIcon size={22} className="text-brand" />快捷命令
        </DialogTitle>
        <DialogDescription className="sr-only">快速跳转页面、切换主题或执行工作区快捷操作</DialogDescription>
        <Command label="全局命令面板" className="flex min-h-0 w-full flex-col">
          <Command.Input data-testid="command-palette-input" placeholder="输入页面名或操作…"
            className="h-11 w-full shrink-0 rounded-[10px] border border-hairline bg-subtle px-3 text-sm outline-none placeholder:text-ink-muted focus-visible:ring-1 focus-visible:ring-brand/30" />
          <Command.List className="max-h-[min(612px,calc(100dvh-180px))] overflow-y-auto">
            <Command.Empty className="py-8 text-center text-xs text-ink-muted">未找到匹配的页面或操作</Command.Empty>
            {onMeetingCommand && item('toggle-recording', '开始 / 暂停 / 继续记录', () => onMeetingCommand('toggle-recording'), 'Alt Shift R')}
            {item('toggle-floating', '切换悬浮窗', onToggleFloatingWindow, 'Alt Shift M', '显示 隐藏 floating overlay')}
            {onMeetingCommand && <>
              {item('explain-now', '立即解释', () => onMeetingCommand('explain-now'), 'Alt Shift E')}
              {item('focus-ask', '快速追问', () => onMeetingCommand('focus-ask'), 'Alt Shift Q')}
              {item('bookmark-latest', '标疑', () => onMeetingCommand('bookmark-latest'), 'Alt Shift B')}
            </>}
            {item('switch-theme', '切换明暗主题', () => setTheme(dark ? 'light' : 'dark'))}
            {onOpenHelpCenter && item('open-help', '帮助中心', onOpenHelpCenter, 'F1', '产品导览 help tour 产品介绍 小聆 重看导览')}
            {(Object.keys(pages) as NavTab[]).map(tab =>
              item('nav-' + tab, NAV_TITLES[tab], () => onSelectTab(tab), '', pages[tab]))}
            {item('theme-system', '跟随系统主题', () => setTheme('system'), '', 'system')}
            {item('theme-light', '切换到浅色模式', () => setTheme('light'), '', 'light 主题')}
            {item('theme-dark', '切换到深色模式', () => setTheme('dark'), '', 'dark 主题')}
            {item('toggle-sidebar', sidebarCollapsed ? '展开侧边栏' : '收起侧边栏', toggleSidebar, '', 'sidebar 折叠 展开 导航')}
            {onOpenWelcome && item('open-welcome', '重看欢迎页', onOpenWelcome, '', 'welcome onboarding 首次 启动 引导 小聆')}
          </Command.List>
        </Command>
      </DialogContent>
    </Dialog>
  );
}
