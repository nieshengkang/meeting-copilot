import { AudioLines, ChartNoAxesCombined, CircleHelp, History, LibraryBig, Settings2 } from 'lucide-react';
import brandEmblem from '../assets/xiaoqi/brand-emblem.png';
import { useThemeStore } from '../stores/themeStore';
import { cn } from './ui';

export type NavTab = 'meeting' | 'knowledge' | 'history' | 'usage' | 'settings';

export interface SidebarProps {
  activeTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
  welcomeMode?: boolean;
  settingsPending?: boolean;
  onOpenHelpCenter?: () => void;
}

export const navLabels = {
  meeting: '实时会议',
  knowledge: '知识库',
  history: '历史纪要',
  usage: '用量统计',
  settings: '系统设置',
};

const icons = { meeting: AudioLines, knowledge: LibraryBig, history: History, usage: ChartNoAxesCombined, settings: Settings2 };

export function Sidebar({ activeTab, onSelectTab, welcomeMode, settingsPending, onOpenHelpCenter }: SidebarProps) {
  const collapsed = useThemeStore((s) => s.sidebarCollapsed);
  const itemClass = cn(
    'relative flex w-full items-center rounded-xl font-medium transition-colors',
    collapsed ? 'h-[62px] flex-col justify-center gap-1 text-[12px]' : 'h-11 gap-3 px-4 text-sm',
  );
  const hoverClass = 'text-ink-secondary hover:bg-subtle hover:text-ink-primary';
  const item = (tab: NavTab) => {
    const Icon = icons[tab];
    const active = tab === activeTab;
    const badge = tab === 'meeting' && welcomeMode ? 'welcome' : tab === 'settings' && settingsPending ? 'settings-pending' : null;
    return (
      <button key={tab} type="button" data-testid={`nav-item-${tab}`}
        aria-current={active ? 'page' : undefined} onClick={() => onSelectTab(tab)}
        className={cn(itemClass, active ? 'bg-brand-soft text-brand dark:text-brand-bright' : hoverClass)}>
        <Icon size={collapsed ? 22 : 19} strokeWidth={active ? 2.1 : 1.75} />
        {navLabels[tab]}
        {badge && (
          <span data-testid={`sidebar-badge-${badge}`} className={cn(
            collapsed ? 'absolute right-3 top-2 h-1.5 w-1.5 rounded-full' : 'ml-auto rounded px-1 text-xs',
            badge === 'welcome' ? 'bg-brand text-white' : 'bg-status-warning text-white',
          )}><span className={collapsed ? 'sr-only' : undefined}>{badge === 'welcome' ? '欢迎' : '待配'}</span></span>
        )}
      </button>
    );
  };
  return (
    <nav aria-label="主导航" data-testid="app-sidebar" data-collapsed={collapsed}
      className={cn('flex shrink-0 flex-col gap-2 overflow-y-auto border-r bg-surface px-[9px] pb-3', collapsed ? 'w-[80px]' : 'w-[205px]')}>
      <div className="app-drag-region mb-3 flex h-[68px] shrink-0 items-center justify-center gap-2">
        <img src={brandEmblem} width={38} height={38} alt="Meeting Copilot" />
        {!collapsed && <strong className="text-base">Meeting Copilot</strong>}
      </div>
      {item('meeting')}
      {item('knowledge')}
      {item('history')}
      {item('usage')}
      <div className="mt-auto pt-4">
        <button type="button" data-testid="help-center-trigger" title="帮助中心 (F1)"
          className={cn(itemClass, hoverClass)} onClick={onOpenHelpCenter}>
          <CircleHelp size={21} strokeWidth={1.75}/>帮助中心
        </button>
      </div>
      {item('settings')}
    </nav>
  );
}
