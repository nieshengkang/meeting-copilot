import type { HTMLAttributes, ReactNode } from 'react';
import { cn } from './cn';

export interface SkeletonProps extends HTMLAttributes<HTMLDivElement> {
  /** Use stronger fill tone for headline/primary placeholders */
  strong?: boolean;
}

/**
 * Wave 15 (Screen P) atomic skeleton primitive.
 * Matches real content dimensions to eliminate CLS layout jumps and respects
 * `prefers-reduced-motion` via `.mc-skeleton`.
 */
export function Skeleton({ className, strong = false, ...props }: SkeletonProps) {
  return (
    <div
      aria-hidden="true"
      className={cn(
        'mc-skeleton rounded-[6px]',
        strong && '!bg-[#DBE0EA] dark:!bg-[#323846]',
        className,
      )}
      {...props}
    />
  );
}

export interface SkeletonTextProps {
  lines?: number;
  className?: string;
}

const DEFAULT_LINE_WIDTHS = ['w-full', 'w-11/12', 'w-4/5', 'w-3/4'];

export function SkeletonText({ lines = 3, className }: SkeletonTextProps) {
  return (
    <div aria-hidden="true" className={cn('space-y-2', className)}>
      {Array.from({ length: lines }).map((_, idx) => (
        <Skeleton
          key={idx}
          className={cn(
            'h-3 rounded-[4px]',
            DEFAULT_LINE_WIDTHS[idx % DEFAULT_LINE_WIDTHS.length],
          )}
        />
      ))}
    </div>
  );
}

/**
 * Continue the splash artwork while the renderer waits for real configuration.
 * Prevents empty-workbench flicker while initial settings and backend connection settle.
 */
export function AppShellBootSkeleton({
  message = '正在读取本机配置和知识库…',
}: {
  message?: string;
}) {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-live="polite"
      data-testid="app-shell-boot-skeleton"
      className="relative flex min-h-0 flex-1 flex-col items-center justify-center overflow-hidden text-center"
      style={{ background: 'var(--ling-sky)' }}
    >
      <img src={import.meta.env.BASE_URL + 'startup-wave.svg'} alt=""
        className="pointer-events-none absolute inset-0 h-full w-full dark:opacity-25"
        style={{ maskImage: 'linear-gradient(90deg,transparent 28%,#000 60%)' }} />
      <div className="relative flex flex-col items-center">
        <img src={import.meta.env.BASE_URL + 'startup-mark.svg'} alt="" width="72" height="72" />
        <strong className="mt-3.5 text-[30px] tracking-[-1px]">Meeting Copilot</strong>
        <p className="mt-0.5 text-sm tracking-[3px]">会议需求评审助手</p>
        <Skeleton strong className="mt-[30px] h-[5px] w-[238px] rounded-full" />
        <p className="mt-3 text-sm text-ink-muted">{message}</p>
      </div>
    </div>
  );
}

/**
 * Screen P3: Knowledge Base document list proportional skeleton (replaces bare spinner).
 * Renders individual white cards directly on canvas matching Figma Screen P3.
 */
const DOC_SKELETON_PRIMARY_WIDTHS = ['w-[160px]', 'w-[142px]', 'w-[124px]', 'w-[152px]'];
const DOC_SKELETON_SUB_WIDTHS = ['w-[110px]', 'w-[124px]', 'w-[138px]', 'w-[116px]'];

export function DocumentListSkeleton({
  rows = 3,
  label = '文档列表首次加载骨架',
}: {
  rows?: number;
  label?: string;
}) {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-live="polite"
      data-testid="kb-doc-list-skeleton"
      className="flex flex-col gap-[10px]"
    >
      <p className="text-[11px] font-medium leading-[16px] text-ink-muted">{label}</p>
      {Array.from({ length: rows }).map((_, idx) => (
        <div
          key={idx}
          className="flex items-center justify-between gap-3 rounded-[10px] border border-hairline bg-surface px-[12px] py-[11px]"
        >
          <div className="flex min-w-0 flex-1 items-center gap-[10px]">
            <Skeleton strong className="h-[26px] w-[26px] shrink-0 rounded-[7px]" />
            <div className="min-w-0 flex-1 space-y-[6px]">
              <Skeleton
                strong
                className={cn(
                  'h-[12px] max-w-full rounded-[4px]',
                  DOC_SKELETON_PRIMARY_WIDTHS[idx % DOC_SKELETON_PRIMARY_WIDTHS.length],
                )}
              />
              <Skeleton
                className={cn(
                  'h-[9px] max-w-full rounded-[4px]',
                  DOC_SKELETON_SUB_WIDTHS[idx % DOC_SKELETON_SUB_WIDTHS.length],
                )}
              />
            </div>
          </div>
          <Skeleton className="h-[20px] w-[44px] shrink-0 rounded-full" />
        </div>
      ))}
    </div>
  );
}

/**
 * Screen P3: Knowledge Base document preview drawer skeleton.
 */
export function DocumentPreviewSkeleton({
  label = '正在加载文档原文与分块…',
}: {
  label?: string;
}) {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-live="polite"
      data-testid="kb-preview-skeleton"
      className="space-y-4 py-3"
    >
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium text-ink-secondary">{label}</span>
        <div className="flex gap-1.5">
          <Skeleton className="h-5 w-14 rounded-full" />
          <Skeleton className="h-5 w-14 rounded-full" />
        </div>
      </div>
      {[0, 1, 2].map((idx) => (
        <div
          key={idx}
          className="space-y-2.5 rounded-[10px] border border-hairline bg-canvas/60 p-3.5"
        >
          <Skeleton strong className="h-3.5 w-44" />
          <SkeletonText lines={3} />
        </div>
      ))}
    </div>
  );
}

/**
 * Screen P3: Glossary term list skeleton.
 */
export function GlossaryListSkeleton({
  rows = 4,
  label = '正在加载术语词典…',
}: {
  rows?: number;
  label?: string;
}) {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-live="polite"
      data-testid="glossary-list-skeleton"
      className="divide-y divide-hairline bg-surface"
    >
      <div className="px-[18px] py-2.5 text-xs font-medium text-ink-secondary">{label}</div>
      {Array.from({ length: rows }).map((_, idx) => (
        <div key={idx} className="flex items-center justify-between gap-4 px-[18px] py-3.5">
          <div className="flex min-w-0 flex-1 items-center gap-3">
            <Skeleton strong className="h-4 w-24 shrink-0" />
            <Skeleton className="h-3.5 w-2/3" />
          </div>
          <Skeleton className="h-5 w-28 shrink-0 rounded-[6px]" />
        </div>
      ))}
    </div>
  );
}

/**
 * Screen P4: History sidebar meeting list skeleton.
 */
export function HistoryListSkeleton({
  rows = 3,
  label = '正在加载历史会议…',
}: {
  rows?: number;
  label?: string;
}) {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-live="polite"
      data-testid="history-list-skeleton"
      className="space-y-[8px] px-1 py-2"
    >
      <div className="px-2 text-[11px] font-medium text-ink-muted">{label}</div>
      {Array.from({ length: rows }).map((_, idx) => (
        <div
          key={idx}
          className={cn(
            'space-y-[6px] rounded-[9px] border bg-surface p-[10px]',
            idx === 0 ? 'border-brand dark:border-brand-hover' : 'border-hairline',
          )}
        >
          <Skeleton strong className="h-[11px] w-[76%] rounded-[4px]" />
          <Skeleton className="h-[9px] w-[54%] rounded-[4px]" />
          <Skeleton className="h-[9px] w-[42%] rounded-[4px]" />
        </div>
      ))}
    </div>
  );
}

/**
 * Screen P4: Granola editorial paper skeleton for meeting detail & background summary.
 */
export function HistoryDetailPaperSkeleton({
  label = '正在加载会议详情…',
  bannerText,
  bannerAction,
}: {
  label?: string;
  bannerText?: string;
  bannerAction?: ReactNode;
}) {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-live="polite"
      data-testid="history-detail-skeleton"
      className="space-y-[12px]"
    >
      {bannerText ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-[10px] border border-border-soft bg-callout px-[12px] py-[9px]">
          <div className="flex items-center gap-[8px] text-[11.5px] font-medium leading-[16px] text-brand dark:text-brand-hover">
            <span
              className="h-[7px] w-[7px] shrink-0 rounded-full bg-brand animate-pulse"
              aria-hidden="true"
            />
            <span>{bannerText}</span>
          </div>
          {bannerAction}
        </div>
      ) : null}
      <div className="space-y-[10px] rounded-[12px] border border-hairline bg-surface px-[26px] py-[22px] shadow-card">
        <div className="flex items-center justify-between gap-3">
          <Skeleton strong className="h-[16px] w-[42%] min-w-[160px] rounded-[5px]" />
          <span className="text-[11px] text-ink-muted">{label}</span>
        </div>
        <div className="flex gap-[6px]">
          <Skeleton className="h-[16px] w-[58px] rounded-full" />
          <Skeleton className="h-[16px] w-[72px] rounded-full" />
        </div>
        <div className="space-y-[8px] pt-1">
          <Skeleton className="h-[10px] w-[92%] rounded-[4px]" />
          <Skeleton className="h-[10px] w-[84%] rounded-[4px]" />
          <Skeleton className="h-[10px] w-[72%] rounded-[4px]" />
        </div>
        <div className="h-px w-full bg-hairline" aria-hidden="true" />
        <Skeleton strong className="h-[13px] w-[28%] min-w-[110px] rounded-[4px]" />
        <div className="space-y-[8px]">
          <Skeleton className="h-[10px] w-[90%] rounded-[4px]" />
          <Skeleton className="h-[10px] w-[76%] rounded-[4px]" />
        </div>
      </div>
    </div>
  );
}

/**
 * Screen P5: 4 KPI card proportional skeleton row for UsageOverviewPage.
 */
export function UsageKpiSkeletonRow() {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-live="polite"
      data-testid="usage-kpi-loading"
      className="grid grid-cols-1 gap-[16px] sm:grid-cols-2 lg:grid-cols-4"
    >
      {[0, 1, 2, 3].map((idx) => (
        <div
          key={idx}
          className="flex flex-col items-start gap-[10px] rounded-[12px] border border-hairline bg-surface px-[18px] py-[16px] shadow-card"
        >
          <Skeleton className="h-[10px] w-[76px] rounded-[4px]" />
          <Skeleton strong className="h-[22px] w-[112px] rounded-[6px]" />
          <Skeleton className="h-[9px] w-[136px] rounded-[4px]" />
        </div>
      ))}
    </div>
  );
}

/**
 * Screen P5: Anti-Fake neutral stepped bar chart skeleton for Usage Insights.
 * Explicitly labeled as structural placeholder (never impersonates real billing data).
 */
const USAGE_SKELETON_BAR_HEIGHTS = [42, 64, 52, 78, 48, 70, 58];

export function UsageChartSkeleton({
  label = '正在聚合本地按日用量统计…',
}: {
  label?: string;
}) {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-live="polite"
      data-testid="usage-daily-loading"
      className="flex h-[184px] flex-col justify-between rounded-[10px] border border-hairline bg-surface px-[14px] py-[12px]"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11.5px] font-medium leading-[17px] text-ink-secondary">
          {label}
        </span>
        <span className="text-[10px] font-normal leading-[15px] text-ink-muted">
          骨架占位 · 非真实数值
        </span>
      </div>
      <div
        aria-hidden="true"
        className="flex flex-1 items-end justify-between gap-3 px-[10px] pt-[10px]"
      >
        {USAGE_SKELETON_BAR_HEIGHTS.map((height, idx) => (
          <div key={idx} className="flex flex-1 items-end justify-center">
            <Skeleton
              className="w-full max-w-[32px] rounded-[5px]"
              style={{ height: `${height}px` }}
            />
          </div>
        ))}
      </div>
    </div>
  );
}

/**
 * Screen P5: Provider cost breakdown table skeleton rows.
 */
export function UsageTableSkeleton({
  label = '正在聚合服务商调用记录...',
}: {
  label?: string;
}) {
  return (
    <tr role="status" aria-busy="true" data-testid="usage-provider-loading">
      <td colSpan={5} className="px-[20px] py-4">
        <div className="space-y-3">
          <div className="text-xs font-medium text-ink-secondary">{label}</div>
          {[0, 1].map((idx) => (
            <div key={idx} className="flex items-center justify-between gap-4">
              <Skeleton strong className="h-3.5 w-44" />
              <Skeleton className="h-4 w-16 rounded-full" />
              <Skeleton className="h-3.5 w-24" />
              <Skeleton className="h-4 w-28 rounded-full" />
              <Skeleton strong className="h-3.5 w-16" />
            </div>
          ))}
        </div>
      </td>
    </tr>
  );
}

/**
 * Screen P2: In-card AI streaming section placeholder (replaces bare italic text while retrieving).
 */
export function ExplainSectionSkeleton({
  label,
  lines = 2,
}: {
  label: string;
  lines?: number;
}) {
  return (
    <div role="status" aria-busy="true" className="space-y-2 py-0.5">
      <div className="flex items-center gap-1.5 text-[12px] font-medium text-brand dark:text-brand-hover">
        <span className="h-1.5 w-1.5 rounded-full bg-brand" aria-hidden="true" />
        <span>{label}</span>
      </div>
      <SkeletonText lines={lines} />
    </div>
  );
}
