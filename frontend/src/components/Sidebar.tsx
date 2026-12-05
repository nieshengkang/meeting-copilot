import {
  BarChart3,
  BookOpen,
  History,
  Mic,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
  Sparkles,
} from 'lucide-react';
import { useThemeStore } from '../stores/themeStore';
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
  cn,
} from './ui';

export type NavTab = 'meeting' | 'knowledge' | 'history' | 'usage' | 'settings';

export interface SidebarProps {
  activeTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
  collapsed?: boolean;
  onToggleCollapse?: () => void;
}

interface NavItemConfig {
  id: NavTab;
  label: string;
  icon: typeof Mic;
}

const MAIN_NAV_ITEMS: readonly NavItemConfig[] = [
  { id: 'meeting', label: '实时会议', icon: Mic },
  { id: 'knowledge', label: '知识库', icon: BookOpen },
  { id: 'history', label: '历史纪要', icon: History },
];

const UTILITY_NAV_ITEMS: readonly NavItemConfig[] = [
  { id: 'usage', label: '用量统计', icon: BarChart3 },
  { id: 'settings', label: '系统设置', icon: Settings },
];

export function Sidebar({
  activeTab,
  onSelectTab,
  collapsed,
  onToggleCollapse,
}: SidebarProps) {
  const storeCollapsed = useThemeStore((s) => s.sidebarCollapsed);
  const storeToggle = useThemeStore((s) => s.toggleSidebar);

  const isCollapsed = collapsed !== undefined ? collapsed : storeCollapsed;
  const handleToggleCollapse = onToggleCollapse ?? storeToggle;

  const renderNavItem = (item: NavItemConfig) => {
    const Icon = item.icon;
    const active = activeTab === item.id;

    const button = (
      <button
        key={item.id}
        type="button"
        data-testid={`nav-item-${item.id}`}
        aria-current={active ? 'page' : undefined}
        aria-label={item.label}
        onClick={() => onSelectTab(item.id)}
        className={cn(
          'group flex h-9 w-full items-center rounded-lg text-sm transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35',
          isCollapsed ? 'justify-center px-0' : 'gap-2.5 px-3',
          active
            ? 'bg-brand-soft font-semibold text-brand dark:text-brand-hover'
            : 'text-ink-secondary hover:bg-subtle/80 hover:text-ink-primary',
        )}
      >
        <Icon
          className={cn(
            'h-[18px] w-[18px] shrink-0 transition-colors',
            active
              ? 'text-brand dark:text-brand-hover'
              : 'text-ink-muted group-hover:text-ink-primary',
          )}
        />
        {!isCollapsed ? <span className="truncate">{item.label}</span> : null}
      </button>
    );

    if (!isCollapsed) {
      return button;
    }

    return (
      <Tooltip key={item.id}>
        <TooltipTrigger asChild>{button}</TooltipTrigger>
        <TooltipContent side="right" sideOffset={10}>
          {item.label}
        </TooltipContent>
      </Tooltip>
    );
  };

  return (
    <TooltipProvider delayDuration={200}>
      <aside
        data-testid="app-sidebar"
        data-collapsed={isCollapsed ? 'true' : 'false'}
        className={cn(
          'flex shrink-0 flex-col border-r border-hairline bg-canvas/90 transition-[width] duration-200 ease-out select-none dark:bg-canvas',
          isCollapsed ? 'w-[64px]' : 'w-[208px]',
        )}
      >
        {/* Brand header — aligned with 52px TopStatusBar & draggable in frameless desktop window */}
        <div
          className={cn(
            'app-drag-region flex h-[52px] shrink-0 items-center border-b border-hairline',
            isCollapsed ? 'justify-center px-2' : 'gap-2.5 px-4',
          )}
        >
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-brand text-white shadow-soft">
            <Sparkles className="h-4 w-4" />
          </div>
          {!isCollapsed ? (
            <div className="min-w-0">
              <div className="truncate text-[14px] font-semibold tracking-tight text-ink-primary">
                Meeting Copilot
              </div>
              <div className="truncate text-[11px] text-ink-muted">
                会议理解助手
              </div>
            </div>
          ) : null}
        </div>

        {/* Main Workspace Navigation */}
        <nav
          className={cn('flex-1 space-y-1 py-3', isCollapsed ? 'px-2.5' : 'px-3')}
          aria-label="主导航"
        >
          {MAIN_NAV_ITEMS.map(renderNavItem)}
        </nav>

        {/* Bottom Utility Navigation + Collapse Control */}
        <div
          className={cn(
            'space-y-1 border-t border-hairline py-2.5',
            isCollapsed ? 'px-2.5' : 'px-3',
          )}
        >
          {UTILITY_NAV_ITEMS.map(renderNavItem)}

          <div className="pt-1">
            {isCollapsed ? (
              <Tooltip>
                <TooltipTrigger asChild>
                  <button
                    type="button"
                    data-testid="sidebar-collapse-toggle"
                    aria-label="展开侧边栏"
                    onClick={handleToggleCollapse}
                    className="flex h-8 w-full items-center justify-center rounded-lg text-ink-muted transition-colors hover:bg-subtle hover:text-ink-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35"
                  >
                    <PanelLeftOpen className="h-4 w-4" />
                  </button>
                </TooltipTrigger>
                <TooltipContent side="right" sideOffset={10}>
                  展开侧边栏
                </TooltipContent>
              </Tooltip>
            ) : (
              <button
                type="button"
                data-testid="sidebar-collapse-toggle"
                aria-label="收起侧边栏"
                onClick={handleToggleCollapse}
                className="flex h-8 w-full items-center gap-2 rounded-lg px-3 text-xs text-ink-muted transition-colors hover:bg-subtle hover:text-ink-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35"
              >
                <PanelLeftClose className="h-4 w-4 shrink-0" />
                <span className="truncate">收起侧边栏</span>
              </button>
            )}
          </div>
        </div>
      </aside>
    </TooltipProvider>
  );
}
