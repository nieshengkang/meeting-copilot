import { useEffect, useState } from 'react';
import { Check, ChevronRight, Monitor, Moon, Search, Sun } from 'lucide-react';
import { useConnectionStore } from '../stores/connectionStore';
import { formatDurationMs, useMeetingStore } from '../stores/meetingStore';
import { type ThemeMode, useThemeStore } from '../stores/themeStore';
import { NAV_TITLES, type NavTab } from './Sidebar';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  cn,
} from './ui';

export interface TopStatusBarProps {
  activeTab?: NavTab;
  onOpenCommandPalette?: () => void;
  configuredWelcome?: boolean;
  preview?: boolean;
  welcomeMode?: boolean;
  appVersion?: string | null;
  onSelectTab?: (tab: NavTab) => void;
}

const THEME_OPTIONS: ReadonlyArray<{
  value: ThemeMode;
  label: string;
  icon: typeof Sun;
}> = [
  { value: 'light', label: '浅色模式', icon: Sun },
  { value: 'dark', label: '深色模式', icon: Moon },
  { value: 'system', label: '跟随系统', icon: Monitor },
];

export function TopStatusBar({
  activeTab = 'meeting',
  welcomeMode, appVersion, configuredWelcome, preview, onOpenCommandPalette,
  onSelectTab,
}: TopStatusBarProps) {
  const collapsed = useThemeStore((s) => s.sidebarCollapsed);
  const theme = useThemeStore((s) => s.theme);
  const setTheme = useThemeStore((s) => s.setTheme);
  const bridgeAvailable = useConnectionStore((s) => s.bridgeAvailable);
  const title = useMeetingStore(s => s.meetingTitle);
  const meetingState = useMeetingStore((s) => s.meetingState);
  const elapsedMs = useMeetingStore((s) => s.elapsedMs);
  const lastStatusAtMs = useMeetingStore((s) => s.lastStatusAtMs);
  const [tickNowMs, setTickNowMs] = useState<number>(() => Date.now());

  useEffect(() => {
    if (meetingState !== 'listening') {
      return;
    }
    setTickNowMs(Date.now());
    const timer = setInterval(() => setTickNowMs(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [meetingState, elapsedMs, lastStatusAtMs]);

  const displayedElapsedMs =
    meetingState === 'listening' && lastStatusAtMs !== null
      ? elapsedMs + Math.max(0, tickNowMs - lastStatusAtMs)
      : elapsedMs;
  const showCrossPageRecordingPill =
    activeTab !== 'meeting' && (meetingState === 'listening' || meetingState === 'paused');
  const activeThemeOption =
    THEME_OPTIONS.find((item) => item.value === theme) ?? THEME_OPTIONS[0];
  const ActiveThemeIcon = activeThemeOption.icon;
  const shortcutEnabled = !welcomeMode || configuredWelcome;
  const subtitle = welcomeMode ? '' : activeTab !== 'meeting' ? '' :
    meetingState === 'idle' ? '会前准备' : title.trim() || '未命名会议';
  return (
    <header data-testid="top-status-bar"
      className={cn('app-drag-region flex h-16 shrink-0 items-center gap-4 pl-[64px]', bridgeAvailable ? 'pr-[152px]' : 'pr-5')}>
      <div data-testid="meeting-window-controls" className="flex min-w-0 flex-1 items-center gap-3">
        <h1 className="shrink-0 text-xl font-semibold tracking-tight">{welcomeMode ? '欢迎引导' : NAV_TITLES[activeTab]}</h1>
        {subtitle && <>
          <ChevronRight size={15} className="shrink-0 text-ink-muted" />
          <span className="truncate text-sm text-ink-secondary" title={subtitle}>{subtitle}</span>
        </>}
        {welcomeMode && (
          <span data-testid="first-launch-titlebar-label"
            className="truncate border-l border-border-soft pl-4 text-xs text-ink-muted">
            {!configuredWelcome && '首次启动引导 · '}Meeting Copilot v{appVersion ?? '1.14.1'}
          </span>
        )}
        {preview && (
          <span className="shrink-0 rounded-md bg-warning-soft px-2 py-1 text-xs text-status-warning">
            界面预览 · 示例数据
          </span>
        )}
      </div>
      <div className="app-no-drag flex shrink-0 items-center gap-2">
        {showCrossPageRecordingPill ? (
          <button
            type="button"
            data-testid="global-recording-pill"
            onClick={() => onSelectTab?.('meeting')}
            title="点击返回实时会议工作台"
            className={cn(
              'inline-flex h-7 items-center gap-1.5 rounded-full border px-2.5 text-xs font-semibold transition-colors',
              meetingState === 'listening'
                ? 'border-status-danger/35 bg-status-danger/10 text-rose-700 hover:bg-status-danger/20 dark:text-rose-200'
                : 'border-status-warning/35 bg-status-warning/10 text-amber-800 hover:bg-status-warning/20 dark:text-amber-200',
            )}
          >
            <span
              className={cn(
                'h-2 w-2 rounded-full',
                meetingState === 'listening'
                  ? 'bg-status-danger animate-pulse'
                  : 'bg-status-warning',
              )}
            />
            <span>{meetingState === 'listening' ? '录音中' : '已暂停'}</span>
            <span className="tabular-nums-strict font-mono text-[11px]">
              {formatDurationMs(displayedElapsedMs)}
            </span>
            <span className="text-[11px] opacity-80">· 返回会议</span>
          </button>
        ) : null}
        {(collapsed || !shortcutEnabled) && (
          <button type="button" data-testid="command-palette-trigger" onClick={onOpenCommandPalette}
            aria-label="快捷命令" title={shortcutEnabled ? '快捷命令 (Ctrl K)' : '快捷命令'}
            className="app-no-drag flex h-9 items-center gap-2 rounded-[10px] border border-hairline bg-surface px-3 text-[13px] text-ink-secondary hover:bg-subtle">
            <Search size={16} />
            <span className="hidden lg:inline">快捷命令</span>
            {shortcutEnabled && <kbd className="hidden rounded bg-subtle px-1.5 py-0.5 font-sans text-[11px] text-ink-muted lg:inline">Ctrl K</kbd>}
          </button>
        )}
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              data-testid="theme-switcher-trigger"
              aria-label={`切换主题（当前：${activeThemeOption.label}）`}
              title={`主题：${activeThemeOption.label}`}
              className="grid h-9 w-9 place-items-center rounded-[10px] text-ink-secondary hover:bg-subtle"
            >
              <ActiveThemeIcon size={18} />
              <span className="sr-only">{activeThemeOption.label}</span>
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-40">
            <DropdownMenuLabel>外观主题</DropdownMenuLabel>
            <DropdownMenuSeparator />
            {THEME_OPTIONS.map((opt) => {
              const Icon = opt.icon;
              const selected = theme === opt.value;
              return (
                <DropdownMenuItem
                  key={opt.value}
                  data-testid={`theme-option-${opt.value}`}
                  onSelect={() => setTheme(opt.value)}
                  className={cn(
                    'justify-between text-xs',
                    selected && 'bg-brand-soft/70 font-medium text-brand dark:text-brand-hover',
                  )}
                >
                  <span className="flex items-center gap-2">
                    <Icon className="h-3.5 w-3.5" />
                    <span>{opt.label}</span>
                  </span>
                  {selected ? <Check className="h-3.5 w-3.5 text-brand dark:text-brand-hover" /> : null}
                </DropdownMenuItem>
              );
            })}
          </DropdownMenuContent>
        </DropdownMenu>

        {!bridgeAvailable ? (
          <div
            aria-hidden="true"
            className="ml-[6px] flex items-center gap-[30px] border-l border-[#E2E8F0] pl-5 text-[#475569] dark:border-hairline dark:text-ink-secondary"
          >
            <span className="inline-flex h-[11px] w-[11px] shrink-0 items-center justify-center">
              <svg width="11" height="11" viewBox="0 0 12 12" fill="none">
                <line x1="1" y1="6" x2="11" y2="6" stroke="currentColor" strokeWidth="1.4" />
              </svg>
            </span>
            <span className="inline-flex h-[11px] w-[11px] shrink-0 items-center justify-center">
              <svg width="11" height="11" viewBox="0 0 12 12" fill="none">
                <rect x="1.5" y="1.5" width="9" height="9" stroke="currentColor" strokeWidth="1.3" />
              </svg>
            </span>
            <span className="inline-flex h-[11px] w-[11px] shrink-0 items-center justify-center">
              <svg width="11" height="11" viewBox="0 0 12 12" fill="none">
                <path d="M2 2l8 8M10 2l-8 8" stroke="currentColor" strokeWidth="1.4" />
              </svg>
            </span>
          </div>
        ) : null}
      </div>
    </header>
  );
}
