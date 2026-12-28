import { AudioLines, BookOpen, ChartNoAxesCombined, CircleHelp, History, Moon,
  PanelLeftClose, PanelLeftOpen, Search, Settings, Sun, type LucideIcon } from 'lucide-react';
import mark from '../assets/ling/mark.svg';
import { useThemeStore } from '../stores/themeStore';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger, cn } from './ui';

export const NAV_TITLES = {
  meeting: '实时会议',
  knowledge: '知识库',
  history: '历史纪要',
  usage: '用量统计',
  settings: '系统设置',
} as const;

export type NavTab = keyof typeof NAV_TITLES;
const icons: Record<NavTab, LucideIcon> = {
  meeting: AudioLines, knowledge: BookOpen, history: History,
  usage: ChartNoAxesCombined, settings: Settings,
};

export interface SidebarProps {
  activeTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
  collapsed?: boolean;
  onToggleCollapse?: () => void;
  welcomeMode?: boolean;
  settingsPending?: boolean;
  onOpenHelpCenter?: () => void;
  onOpenCommandPalette?: () => void;
}

export function Sidebar({
  activeTab, onSelectTab, collapsed, onToggleCollapse, welcomeMode = false,
  settingsPending = false, onOpenHelpCenter, onOpenCommandPalette,
}: SidebarProps) {
  const preference = useThemeStore(s => s.sidebarCollapsed);
  const toggle = useThemeStore(s => s.toggleSidebar);
  const dark = useThemeStore(s => s.resolvedTheme === 'dark');
  const setTheme = useThemeStore(s => s.setTheme);
  const folded = collapsed ?? preference;
  const toggleLabel = folded ? '展开侧边栏' : '收起侧边栏';
  const ToggleIcon = folded ? PanelLeftOpen : PanelLeftClose;

  function row(label: string, Icon: LucideIcon, action: () => void, tab?: NavTab, shortcut?: string) {
    const active = tab === activeTab;
    const welcome = welcomeMode && tab === 'meeting';
    const pending = settingsPending && tab === 'settings';
    const item = (
      <button type="button" key={label} onClick={action}
        data-testid={tab ? `nav-item-${tab}` : shortcut === 'Ctrl K' ? 'sidebar-command-palette' : undefined}
        aria-current={active ? 'page' : undefined} aria-label={label}
        className={cn('ling-nav-item relative app-no-drag', shortcut === 'Ctrl K' && 'ling-nav-search')}>
        <Icon size={18} strokeWidth={1.8} aria-hidden />
        {folded && <span className="sr-only">{label}</span>}
        {folded && (welcome || pending) && (
          <span data-testid={welcome ? 'sidebar-badge-welcome' : 'sidebar-badge-settings-pending'}
            className={cn('absolute right-1.5 top-1.5 h-1.5 w-1.5 rounded-full', active ? 'bg-white' : 'bg-status-warning')}>
            <span className="sr-only">{welcome ? '欢迎' : '待配'}</span>
          </span>
        )}
        {!folded && <>
          <span className="mr-auto truncate">{label}</span>
          {shortcut && <kbd>{shortcut}</kbd>}
          {(welcome || pending) && <span data-testid={welcome ? 'sidebar-badge-welcome' : 'sidebar-badge-settings-pending'}
            className={cn('rounded-md px-1.5 text-[11px] leading-5', active ? 'bg-white/20' : 'bg-warning-soft text-status-warning')}>
            {welcome ? '欢迎' : '待配'}
          </span>}
        </>}
      </button>
    );
    return folded ? (
      <Tooltip key={label}>
        <TooltipTrigger asChild>{item}</TooltipTrigger>
        <TooltipContent side="right">{label} {shortcut} {welcome ? '欢迎' : pending ? '待配' : null}</TooltipContent>
      </Tooltip>
    ) : item;
  }

  return (
    <TooltipProvider delayDuration={200}>
      <aside data-testid="app-sidebar" data-collapsed={folded}
        className={cn('ling-sidebar relative flex shrink-0 select-none flex-col border-r border-hairline',
          folded ? 'w-[70px] px-[11px]' : 'w-[214px] px-[15px]')}>
        <div className="app-drag-region flex h-[76px] shrink-0 items-center justify-center gap-2.5 whitespace-nowrap text-[18px] font-bold tracking-tight">
          <img src={mark} width={35} height={35} draggable={false} alt={folded ? 'Meeting Copilot' : ''} />
          {!folded && 'Meeting Copilot'}
        </div>
        <button type="button" data-testid="sidebar-collapse-toggle" onClick={onToggleCollapse ?? toggle}
          aria-label={toggleLabel} title={toggleLabel} aria-expanded={!folded}
          className="app-no-drag absolute left-[calc(100%+24px)] top-[22px] z-20 grid h-8 w-8 place-items-center rounded-lg text-ink-muted transition-colors hover:bg-brand-soft hover:text-brand">
          <ToggleIcon size={18} />
        </button>
        {onOpenCommandPalette && row('快捷命令', Search, onOpenCommandPalette, undefined, 'Ctrl K')}
        <nav className="flex flex-col gap-1.5" aria-label="主导航">
          {(Object.keys(NAV_TITLES) as NavTab[]).map(tab =>
            row(NAV_TITLES[tab], icons[tab], () => onSelectTab(tab), tab))}
        </nav>
        <div className="mb-4 mt-auto flex flex-col border-t border-hairline pt-2.5">
          {onOpenHelpCenter && row('帮助中心', CircleHelp, onOpenHelpCenter, undefined, 'F1')}
          {row(dark ? '浅色模式' : '深色模式', dark ? Sun : Moon, () => setTheme(dark ? 'light' : 'dark'))}
        </div>
      </aside>
    </TooltipProvider>
  );
}
