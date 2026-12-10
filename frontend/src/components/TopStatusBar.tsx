import { useEffect, useState } from 'react';
import { Check, FlaskConical, HelpCircle, Monitor, Moon, Search, Sun } from 'lucide-react';
import {
  resolveActiveRuntimeProfile,
  useConnectionStore,
} from '../stores/connectionStore';
import { formatDurationMs, useMeetingStore } from '../stores/meetingStore';
import { classifyMockStatus, useSettingsStore } from '../stores/settingsStore';
import { type ThemeMode, useThemeStore } from '../stores/themeStore';
import type { NavTab } from './Sidebar';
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
  onOpenHelpCenter?: () => void;
  onSelectTab?: (tab: NavTab) => void;
}

const TAB_HEADER_META: Record<NavTab, { title: string; subtitle: string }> = {
  meeting: {
    title: '实时会议',
    subtitle: '双声道实时转写、语境解释与随行追问',
  },
  knowledge: {
    title: '知识库',
    subtitle: '业务文档管理、术语词典与混合检索',
  },
  history: {
    title: '历史纪要',
    subtitle: '历史会议回溯、全文检索与纪要导出',
  },
  usage: {
    title: '用量统计',
    subtitle: '本机语音识别时长与模型消耗估算',
  },
  settings: {
    title: '系统设置',
    subtitle: '模型服务商、音频采集与外观偏好',
  },
};

const THEME_OPTIONS: ReadonlyArray<{
  value: ThemeMode;
  label: string;
  icon: typeof Sun;
}> = [
  { value: 'light', label: '浅色模式', icon: Sun },
  { value: 'dark', label: '暗黑模式', icon: Moon },
  { value: 'system', label: '跟随系统', icon: Monitor },
];

export function TopStatusBar({
  activeTab = 'meeting',
  onOpenCommandPalette,
  onOpenHelpCenter,
  onSelectTab,
}: TopStatusBarProps) {
  const theme = useThemeStore((s) => s.theme);
  const setTheme = useThemeStore((s) => s.setTheme);
  const bridgeAvailable = useConnectionStore((s) => s.bridgeAvailable);
  const serverStatus = useConnectionStore((s) => s.serverStatus);
  const appStatus = useConnectionStore((s) => s.appStatus);
  const connection = useConnectionStore((s) => s.connection);

  const settings = useSettingsStore((s) => s.settings);
  const connectivityResults = useSettingsStore((s) => s.connectivityResults);
  const meetingId = useMeetingStore((s) => s.meetingId);
  const meetingSourceMode = useMeetingStore((s) => s.sourceMode);
  const meetingIsMock = useMeetingStore((s) => s.isMock);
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

  const runtimeProfile = resolveActiveRuntimeProfile(
    serverStatus,
    appStatus,
    connection,
  );
  const mockStatus = classifyMockStatus({
    settings,
    connectivityResults,
    meetingId,
    meetingState,
    meetingSourceMode,
    meetingIsMock,
    runtimeProfile,
  });

  const meta = TAB_HEADER_META[activeTab] ?? TAB_HEADER_META.meeting;
  const activeThemeOption =
    THEME_OPTIONS.find((item) => item.value === theme) ?? THEME_OPTIONS[0];
  const ActiveThemeIcon = activeThemeOption.icon;

  return (
    <header
      data-testid="top-status-bar"
      className={cn(
        'app-drag-region flex h-[52px] shrink-0 items-center justify-between gap-4 border-b border-[#E5ECF5] bg-surface/90 pl-5 backdrop-blur-md dark:border-hairline dark:bg-surface',
        bridgeAvailable ? 'pr-[152px]' : 'pr-5',
      )}
    >
      {/* Left: Contextual module title & subtitle */}
      <div className="flex min-w-0 items-baseline gap-2.5">
        <h1 className="truncate text-[18px] font-bold leading-6 tracking-[-0.01em] text-ink-primary">
          {meta.title}
        </h1>
        <span className="hidden truncate text-xs text-ink-muted xl:inline">
          {meta.subtitle}
        </span>
      </div>

      {/* Center: Command palette search trigger */}
      <div className="flex flex-1 justify-center px-2">
        <button
          type="button"
          data-testid="command-palette-trigger"
          onClick={onOpenCommandPalette}
          className="app-no-drag flex h-[34px] w-full max-w-[360px] items-center justify-between gap-3 rounded-[8px] border border-[#DCE5F2] bg-surface px-3 text-[12.5px] text-[#94A3B8] transition-colors hover:border-border-soft hover:bg-subtle/70 hover:text-ink-secondary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35 dark:border-hairline dark:bg-canvas/90 dark:text-ink-muted"
        >
          <span className="flex min-w-0 items-center gap-2">
            <Search className="h-[15px] w-[15px] shrink-0 text-[#64748B] dark:text-ink-muted" />
            <span className="truncate">搜索页面、功能或快捷操作...</span>
          </span>
          <kbd className="shrink-0 rounded-[5px] border border-[#E2E8F0] bg-[#F1F5F9] px-1.5 py-0.5 font-sans text-[11px] font-medium text-[#64748B] dark:border-hairline dark:bg-subtle dark:text-ink-muted">
            Ctrl K
          </kbd>
        </button>
      </div>

      {/* Right: Cross-page Recording Pill (M8-FE-002) + Subtle demo badge + Help + Theme switcher + Win11 controls */}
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

        {mockStatus.kind !== 'none' ? (
          <button
            type="button"
            data-testid="top-mock-badge"
            data-mock-kind={mockStatus.kind}
            onClick={() => onSelectTab?.('settings')}
            title={mockStatus.title}
            className="inline-flex h-7 items-center gap-1.5 rounded-full border border-status-warning/30 bg-status-warning/10 px-2.5 text-xs font-medium text-amber-800 transition-colors hover:bg-status-warning/15 dark:text-amber-200"
          >
            <FlaskConical className="h-3.5 w-3.5 text-status-warning" />
            <span>{mockStatus.label}</span>
          </button>
        ) : null}

        {onOpenHelpCenter ? (
          <button
            type="button"
            data-testid="help-center-trigger"
            aria-label="打开帮助中心与产品导览"
            title="帮助中心与产品导览"
            onClick={onOpenHelpCenter}
            className="inline-flex h-[34px] items-center gap-1.5 rounded-[8px] border border-[#D4DEEC] bg-surface px-3 text-[12.5px] font-medium text-[#1E293B] shadow-soft transition-colors hover:bg-subtle hover:text-ink-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35 dark:border-hairline dark:text-ink-secondary"
          >
            <HelpCircle className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">帮助</span>
          </button>
        ) : null}

        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              data-testid="theme-switcher-trigger"
              aria-label={`切换主题（当前：${activeThemeOption.label}）`}
              title={`主题：${activeThemeOption.label}`}
              className="inline-flex h-[34px] items-center gap-1.5 rounded-[8px] border border-[#D4DEEC] bg-surface px-3 text-[12.5px] font-medium text-[#1E293B] shadow-soft transition-colors hover:bg-subtle hover:text-ink-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/35 dark:border-hairline dark:text-ink-secondary"
            >
              <ActiveThemeIcon className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">{activeThemeOption.label}</span>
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
            className="ml-[6px] flex items-center gap-[14px] border-l border-[#E2E8F0] pl-[10px] text-[#475569] dark:border-hairline dark:text-ink-secondary"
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
