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
  const themePref = useThemeStore((s) => s.theme);
  const resolvedTheme = useThemeStore((s) => s.resolvedTheme);
  const setTheme = useThemeStore((s) => s.setTheme);

  const isCollapsed = collapsed !== undefined ? collapsed : storeCollapsed;
  const handleToggleCollapse = onToggleCollapse ?? storeToggle;

  const appearanceSummary =
    themePref === 'system'
      ? `${resolvedTheme === 'dark' ? '深色' : '浅色'} · 跟随系统`
      : resolvedTheme === 'dark'
        ? '深色'
        : '浅色';

  const handleCycleTheme = () => {
    const next = resolvedTheme === 'dark' ? 'light' : 'dark';
    setTheme(next);
  };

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
                className="shrink-0 rounded-full bg-surface px-[6px] py-[1px] text-[10px] font-medium leading-[15px] text-brand dark:bg-brand/20 dark:text-brand-hover"
              >
                欢迎
              </span>
            ) : null}
            {item.id === 'settings' && settingsPending ? (
              <span
                data-testid="sidebar-badge-settings-pending"
                className="shrink-0 rounded-full bg-callout px-[6px] py-[1px] text-[10px] font-medium leading-[15px] text-status-warning dark:bg-warning-soft dark:text-amber-300"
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
          'group/sidebar relative flex h-full shrink-0 flex-col justify-between border-r border-hairline pb-[16px] transition-[width] duration-200 ease-out select-none',
          welcomeMode ? 'bg-surface pt-[18px]' : 'bg-canvas pt-[20px]',
          isCollapsed ? 'w-[64px] px-[8px]' : 'w-[188px] px-[12px]',
        )}
      >
        {/* Top Section: BrandLogo + Navigation (Screen O1 groups all 5 navs at top; regular workspace splits main/utility) */}
        <div
          className={cn(
            'flex w-full flex-col',
            welcomeMode ? 'gap-[18px]' : 'gap-[22px]',
          )}
        >
          <div
            className={cn(
              'app-drag-region flex items-center',
              isCollapsed
                ? 'justify-center pt-[4px]'
                : welcomeMode
                  ? 'gap-[9px] px-[6px]'
                  : 'gap-[10px] pl-[8px] pt-[4px]',
            )}
          >
            {welcomeMode ? (
              <div className="flex h-[28px] w-[28px] shrink-0 items-center justify-center rounded-[8px] bg-gradient-to-br from-[#4C82FF] via-[#3370FF] to-[#245BDB] shadow-[0_4px_10px_rgba(51,112,255,0.28)]">
                <img src={iconBrandWave} alt="" width={16} height={16} />
              </div>
            ) : (
              <div className="flex h-[34px] w-[34px] shrink-0 items-center justify-center rounded-[8px] bg-brand">
                <img src={iconBrandWave} alt="" width={18} height={18} />
              </div>
            )}
            {!isCollapsed ? (
              welcomeMode ? (
                <div className="flex min-w-0 flex-col items-start gap-px">
                  <div className="truncate text-[13px] font-bold leading-[19px] text-ink-primary">
                    Meeting Copilot
                  </div>
                  <div className="truncate text-[10px] font-normal leading-[15px] text-ink-muted">
                    实时需求评审副驾驶
                  </div>
                </div>
              ) : (
                <div className="flex min-w-0 flex-col items-start">
                  <div className="truncate text-[14px] font-bold leading-[18px] text-ink-primary">
                    Meeting
                  </div>
                  <div className="truncate text-[13px] font-medium leading-[16px] text-ink-secondary">
                    Copilot
                  </div>
                </div>
              )
            ) : null}
          </div>

          <nav className="flex w-full flex-col gap-[4px]" aria-label="主导航">
            {MAIN_NAV_ITEMS.map(renderNavItem)}
            {welcomeMode ? UTILITY_NAV_ITEMS.map(renderNavItem) : null}
          </nav>
        </div>

        {/* Bottom Utility Section: Screen O1 Appearance + Help Footer vs Regular Utility Nav */}
        {welcomeMode ? (
          !isCollapsed ? (
            <div className="flex w-full flex-col gap-[6px] border-t border-hairline px-[6px] pt-[12px] text-[11px] leading-[16px]">
              <button
                type="button"
                data-testid="sidebar-appearance-toggle"
                onClick={handleCycleTheme}
                className="truncate text-left font-normal text-ink-muted transition-colors hover:text-ink-primary"
                title="点击快速切换浅色 / 深色外观"
              >
                外观：{appearanceSummary}
              </button>
              {onOpenHelpCenter ? (
                <button
                  type="button"
                  data-testid="sidebar-help-btn"
                  onClick={onOpenHelpCenter}
                  className="truncate text-left font-medium text-ink-secondary transition-colors hover:text-ink-primary"
                >
                  帮助中心 &amp; 导览 (F1)
                </button>
              ) : null}
            </div>
          ) : (
            <div />
          )
        ) : (
          <div className="flex w-full flex-col gap-[4px]">
            {UTILITY_NAV_ITEMS.map(renderNavItem)}
          </div>
        )}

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
