import { useId } from 'react';
import {
  BarChart3,
  Clock,
  FileText,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
  Video,
} from 'lucide-react';
import brandEmblem from '../assets/xiaoqi/brand-emblem.png';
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
  /** Screen 03: Floating frosted glass sidebar over top ribbon backdrop */
  floatingGlass?: boolean;
}

interface NavItemConfig {
  id: NavTab;
  label: string;
  icon: typeof Video;
}

const NAV_ITEMS: readonly NavItemConfig[] = [
  {
    id: 'meeting',
    label: '实时会议',
    icon: Video,
  },
  {
    id: 'knowledge',
    label: '知识库',
    icon: FileText,
  },
  {
    id: 'history',
    label: '历史纪要',
    icon: Clock,
  },
  {
    id: 'usage',
    label: '用量统计',
    icon: BarChart3,
  },
  {
    id: 'settings',
    label: '系统设置',
    icon: Settings,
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
  floatingGlass = true,
}: SidebarProps) {
  const shieldId = useId();
  const shieldGradA = `${shieldId}-a`;
  const shieldGradB = `${shieldId}-b`;

  const storeCollapsed = useThemeStore((s) => s.sidebarCollapsed);
  const storeToggle = useThemeStore((s) => s.toggleSidebar);

  const isCollapsed = collapsed !== undefined ? collapsed : storeCollapsed;
  const handleToggleCollapse = onToggleCollapse ?? storeToggle;
  void onOpenHelpCenter;
  const singleLineBrand = floatingGlass || welcomeMode || activeTab === 'knowledge';

  const renderNavIcon = (item: NavItemConfig, active: boolean) => {
    const Icon = item.icon;
    return (
      <Icon
        aria-hidden="true"
        className={cn(
          'h-[17px] w-[17px] shrink-0 transition-colors',
          active
            ? 'text-white'
            : 'text-[#64748B] group-hover:text-ink-primary dark:text-ink-secondary dark:hover:text-ink-primary',
        )}
        strokeWidth={2}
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
          'group relative flex h-[42px] w-full items-center rounded-[10px] text-[14px] leading-[20px] transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35',
          isCollapsed ? 'justify-center px-0' : 'gap-[10px] px-[12px]',
          active
            ? 'bg-[linear-gradient(135deg,#2D7CFF_0%,#1C5EE8_100%)] font-semibold text-white shadow-[0_8px_18px_rgba(37,99,235,0.28)]'
            : 'font-medium text-[#334155] hover:bg-[#EEF4FF]/75 hover:text-[#0F172A] dark:text-ink-secondary dark:hover:bg-subtle/80 dark:hover:text-ink-primary',
        )}
      >
        {renderNavIcon(item, active)}
        {!isCollapsed ? (
          <span className="flex min-w-0 flex-1 items-center justify-between gap-1.5">
            <span className="truncate whitespace-nowrap">{item.label}</span>
            {item.id === 'meeting' && welcomeMode ? (
              <span
                data-testid="sidebar-badge-welcome"
                className={cn(
                  'shrink-0 rounded-full px-[8px] py-[2px] text-[11px] font-semibold leading-[14px]',
                  active
                    ? 'bg-white/[0.22] text-white'
                    : 'bg-[#EEF4FF] text-[#2563EB] dark:bg-brand/20 dark:text-brand-bright',
                )}
              >
                欢迎
              </span>
            ) : null}
            {item.id === 'settings' && settingsPending ? (
              <span
                data-testid="sidebar-badge-settings-pending"
                className={cn(
                  'shrink-0 rounded-full px-[8px] py-[2px] text-[11px] font-semibold leading-[14px]',
                  active
                    ? 'bg-white/[0.22] text-white'
                    : 'bg-[#FEF3C7] text-[#D97706] dark:bg-warning-soft dark:text-amber-300',
                )}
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
          'group/sidebar relative flex shrink-0 flex-col justify-between transition-[width] duration-200 ease-out select-none',
          floatingGlass
            ? 'z-[10] my-[10px] mb-[12px] ml-[12px] h-[calc(100%-22px)] rounded-[14px] border border-white/95 bg-white/[0.78] pt-[16px] pb-[14px] shadow-[0_8px_28px_rgba(15,23,42,0.06)] [backdrop-filter:blur(22px)] [-webkit-backdrop-filter:blur(22px)] dark:border-hairline dark:bg-surface/80'
            : 'z-[10] h-full border-r border-hairline bg-surface pt-[20px] pb-[16px]',
          isCollapsed ? 'w-[64px] px-[8px]' : 'w-[214px] px-[14px]',
        )}
      >
        {/* Top Section: BrandLogo + Unified 5-Item Navigation */}
        <div
          className={cn(
            'flex w-full flex-col',
            floatingGlass ? 'gap-[18px]' : 'gap-[22px]',
          )}
        >
          <div
            className={cn(
              'app-drag-region flex items-center',
              isCollapsed
                ? 'justify-center pt-[2px]'
                : 'gap-[10px] px-[4px] pt-[2px]',
            )}
          >
            <img
              src={brandEmblem}
              alt=""
              aria-hidden="true"
              className={cn(
                'shrink-0 object-cover shadow-[0_6px_14px_rgba(37,99,235,0.24)]',
                isCollapsed
                  ? 'h-[36px] w-[36px] rounded-[10px]'
                  : 'h-[40px] w-[40px] rounded-[11px]',
              )}
            />
            {!isCollapsed ? (
              singleLineBrand ? (
                <div className="whitespace-nowrap text-[15px] font-bold leading-[1.15] tracking-[-0.015em] text-ink-primary">
                  Meeting Copilot
                </div>
              ) : (
                <div className="flex min-w-0 flex-col items-start text-[16.5px] font-bold leading-[1.15] tracking-[-0.015em] text-ink-primary">
                  <span>Meeting</span>
                  <span>Copilot</span>
                </div>
              )
            ) : null}
          </div>

          <nav className="flex w-full flex-col gap-[6px]" aria-label="主导航">
            {NAV_ITEMS.map(renderNavItem)}
          </nav>
        </div>

        {/* Bottom Section: DPAPI 3D Blue Shield Card */}
        <div className="flex w-full flex-col">
          <div
            title={floatingGlass ? 'DPAPI 数据加密保护中' : 'DPAPI 本地加密'}
            className={cn(
              'flex h-[44px] w-full items-center rounded-[10px] border border-[#E2E8F0] bg-surface shadow-[0_2px_8px_rgba(15,23,42,0.04)] dark:border-hairline',
              isCollapsed
                ? 'justify-center px-0'
                : floatingGlass
                  ? 'gap-[8px] px-[10px]'
                  : 'gap-[9px] px-[12px]',
            )}
          >
            <svg
              width="20"
              height="22"
              viewBox="0 0 24 26"
              fill="none"
              aria-hidden="true"
              className="shrink-0"
            >
              <defs>
                <linearGradient
                  id={shieldGradA}
                  x1="2"
                  y1="2"
                  x2="22"
                  y2="24"
                  gradientUnits="userSpaceOnUse"
                >
                  <stop offset="0%" stopColor="#60A5FA" />
                  <stop offset="100%" stopColor="#2563EB" />
                </linearGradient>
                <linearGradient
                  id={shieldGradB}
                  x1="12"
                  y1="2"
                  x2="22"
                  y2="24"
                  gradientUnits="userSpaceOnUse"
                >
                  <stop offset="0%" stopColor="#3B82F6" />
                  <stop offset="100%" stopColor="#1D4ED8" />
                </linearGradient>
              </defs>
              <path
                d="M12 1.5L3 5.2v6.4c0 5.9 3.84 11.2 9 12.9 5.16-1.7 9-7 9-12.9V5.2L12 1.5z"
                fill={`url(#${shieldGradA})`}
              />
              <path
                d="M12 1.5v23c5.16-1.7 9-7 9-12.9V5.2L12 1.5z"
                fill={`url(#${shieldGradB})`}
              />
              <path
                d="M12 2.4L4 5.7v5.9c0 5.3 3.35 10.1 8 11.7 4.65-1.6 8-6.4 8-11.7V5.7L12 2.4z"
                stroke="rgba(255,255,255,0.45)"
                strokeWidth="1"
              />
              <path
                d="M9.2 12.5l2.1 2.1 4.1-4.3"
                stroke="#FFFFFF"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
            {!isCollapsed ? (
              <span
                className={cn(
                  'whitespace-nowrap font-medium text-[#334155] dark:text-ink-secondary',
                  floatingGlass ? 'text-[11.5px] tracking-[-0.01em]' : 'text-[12.5px]',
                )}
              >
                {floatingGlass ? 'DPAPI 数据加密保护中' : 'DPAPI 本地加密'}
              </span>
            ) : null}
          </div>
        </div>

        {/* Subtle Edge Collapse Toggle */}
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              data-testid="sidebar-collapse-toggle"
              aria-label={isCollapsed ? '展开侧边栏' : '收起侧边栏'}
              onClick={handleToggleCollapse}
              className="app-no-drag absolute right-[-12px] top-[56px] z-30 flex h-[24px] w-[24px] items-center justify-center rounded-full border border-[#DCE5F2] bg-white text-[#64748B] opacity-0 shadow-[0_2px_8px_rgba(15,23,42,0.10)] transition-all hover:border-[#93C5FD] hover:text-[#2563EB] focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35 group-hover/sidebar:opacity-100 dark:border-hairline dark:bg-surface dark:text-ink-secondary dark:hover:text-ink-primary"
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
