import {
  BarChart3,
  BookOpen,
  FileText,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
  Video,
} from 'lucide-react';
import iconBrandWave from '../assets/figma/icon-brand-wave.svg';
import navHistoryIcon from '../assets/figma/nav-history.svg';
import navKnowledgeIcon from '../assets/figma/nav-knowledge.svg';
import navMeetingIcon from '../assets/figma/nav-meeting.svg';
import navSettingsIcon from '../assets/figma/nav-settings.svg';
import navUsageIcon from '../assets/figma/nav-usage.svg';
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
  /** Wave 15 (Screen O1): Highlight welcome pill on Meeting nav and show F1 help link */
  welcomeMode?: boolean;
  /** Wave 15 (Screen O1): Show subtle amber "待配" badge on Settings when models are unconfigured */
  settingsPending?: boolean;
  onOpenHelpCenter?: () => void;
}

interface NavItemConfig {
  id: NavTab;
  label: string;
  figmaSrc: string;
  figmaIsBrandColored?: boolean;
  icon: typeof Video;
  isUtility?: boolean;
}

const MAIN_NAV_ITEMS: readonly NavItemConfig[] = [
  {
    id: 'meeting',
    label: '实时会议',
    figmaSrc: navMeetingIcon,
    figmaIsBrandColored: true,
    icon: Video,
  },
  {
    id: 'knowledge',
    label: '知识库',
    figmaSrc: navKnowledgeIcon,
    icon: BookOpen,
  },
  {
    id: 'history',
    label: '历史纪要',
    figmaSrc: navHistoryIcon,
    icon: FileText,
  },
];

const UTILITY_NAV_ITEMS: readonly NavItemConfig[] = [
  {
    id: 'usage',
    label: '用量统计',
    figmaSrc: navUsageIcon,
    icon: BarChart3,
    isUtility: true,
  },
  {
    id: 'settings',
    label: '系统设置',
    figmaSrc: navSettingsIcon,
    icon: Settings,
    isUtility: true,
  },
];

export function Sidebar({
  activeTab,
  onSelectTab,
  collapsed,
  onToggleCollapse,
  welcomeMode = false,
  settingsPending = false,
  onOpenHelpCenter,
}: SidebarProps) {
  const storeCollapsed = useThemeStore((s) => s.sidebarCollapsed);
  const storeToggle = useThemeStore((s) => s.toggleSidebar);

  const isCollapsed = collapsed !== undefined ? collapsed : storeCollapsed;
  const handleToggleCollapse = onToggleCollapse ?? storeToggle;

  const renderNavIcon = (item: NavItemConfig, active: boolean) => {
    const useExactFigmaAsset =
      (item.figmaIsBrandColored && active) || (!item.figmaIsBrandColored && !active);
    if (useExactFigmaAsset) {
      return (
        <span className="inline-flex h-[16px] w-[16px] shrink-0 items-center justify-center">
          <img
            src={item.figmaSrc}
            alt=""
            width={16}
            height={16}
            className={cn(!item.figmaIsBrandColored && 'dark:brightness-125')}
          />
        </span>
      );
    }
    const Icon = item.icon;
    return (
      <Icon
        className={cn(
          'h-[16px] w-[16px] shrink-0 transition-colors',
          active
            ? 'text-brand dark:text-brand-hover'
            : 'text-ink-secondary group-hover:text-ink-primary',
        )}
        strokeWidth={1.65}
      />
    );
  };

  const renderNavItem = (item: NavItemConfig) => {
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
          'group relative flex w-full items-center rounded-[8px] text-[13.5px] leading-[18px] transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35',
          isCollapsed ? 'justify-center px-0 py-[9px]' : 'gap-[10px] px-[12px] py-[9px]',
          active
            ? 'bg-brand-soft font-medium text-brand dark:text-brand-hover'
            : item.isUtility
              ? 'font-normal text-ink-secondary hover:bg-subtle/80 hover:text-ink-primary'
              : 'font-normal text-ink-primary hover:bg-subtle/80',
        )}
      >
        {renderNavIcon(item, active)}
        {!isCollapsed ? (
          <span className="flex min-w-0 flex-1 items-center justify-between gap-1.5">
            <span className="truncate whitespace-nowrap">{item.label}</span>
            {item.id === 'meeting' && welcomeMode ? (
              <span
                data-testid="sidebar-badge-welcome"
                className="shrink-0 rounded-full bg-surface/90 px-1.5 py-0.5 text-[10px] font-medium leading-none text-brand shadow-xs dark:bg-brand/20 dark:text-brand-hover"
              >
                欢迎
              </span>
            ) : null}
            {item.id === 'settings' && settingsPending ? (
              <span
                data-testid="sidebar-badge-settings-pending"
                className="shrink-0 rounded-full bg-status-warning/15 px-1.5 py-0.5 text-[10px] font-medium leading-none text-amber-700 dark:text-amber-300"
              >
                待配
              </span>
            ) : null}
          </span>
        ) : null}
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
          'group/sidebar relative flex h-full shrink-0 flex-col justify-between border-r border-hairline bg-canvas pb-[16px] pt-[20px] transition-[width] duration-200 ease-out select-none',
          isCollapsed ? 'w-[64px] px-[8px]' : 'w-[188px] px-[12px]',
        )}
      >
        {/* Top Section: BrandLogo + NavPrimary */}
        <div className="flex w-full flex-col gap-[22px]">
          <div
            className={cn(
              'app-drag-region flex items-center',
              isCollapsed ? 'justify-center pt-[4px]' : 'gap-[10px] pl-[8px] pt-[4px]',
            )}
          >
            <div className="flex h-[34px] w-[34px] shrink-0 items-center justify-center rounded-[8px] bg-brand">
              <img src={iconBrandWave} alt="" width={18} height={18} />
            </div>
            {!isCollapsed ? (
              <div className="flex min-w-0 flex-col items-start">
                <div className="truncate text-[14px] font-bold leading-[18px] text-ink-primary">
                  Meeting
                </div>
                <div className="truncate text-[13px] font-medium leading-[16px] text-ink-secondary">
                  Copilot
                </div>
              </div>
            ) : null}
          </div>

          <nav className="flex w-full flex-col gap-[4px]" aria-label="主导航">
            {MAIN_NAV_ITEMS.map(renderNavItem)}
          </nav>
        </div>

        {/* Bottom Utility Navigation (Matches Figma Screen A NavBottom + Screen O1 Help shortcut) */}
        <div className="flex w-full flex-col gap-[4px]">
          {UTILITY_NAV_ITEMS.map(renderNavItem)}
          {!isCollapsed && welcomeMode && onOpenHelpCenter ? (
            <button
              type="button"
              data-testid="sidebar-help-btn"
              onClick={onOpenHelpCenter}
              className="mt-1 flex w-full items-center justify-between rounded-[8px] px-[12px] py-[6px] text-[11.5px] leading-[16px] text-ink-muted transition-colors hover:bg-subtle/80 hover:text-ink-primary"
            >
              <span className="truncate">帮助中心 &amp; 导览 (F1)</span>
            </button>
          ) : null}
        </div>

        {/* Subtle Edge Collapse Toggle (revealed on hover/focus so resting state matches Figma 1:1) */}
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              data-testid="sidebar-collapse-toggle"
              aria-label={isCollapsed ? '展开侧边栏' : '收起侧边栏'}
              onClick={handleToggleCollapse}
              className="app-no-drag absolute right-[-11px] top-[28px] z-20 flex h-[22px] w-[22px] items-center justify-center rounded-full border border-hairline bg-surface text-ink-muted opacity-0 shadow-soft transition-opacity hover:border-border-soft hover:text-ink-primary focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35 group-hover/sidebar:opacity-100"
            >
              {isCollapsed ? (
                <PanelLeftOpen className="h-3 w-3" />
              ) : (
                <PanelLeftClose className="h-3 w-3" />
              )}
            </button>
          </TooltipTrigger>
          <TooltipContent side="right" sideOffset={8}>
            {isCollapsed ? '展开侧边栏' : '收起侧边栏'}
          </TooltipContent>
        </Tooltip>
      </aside>
    </TooltipProvider>
  );
}
