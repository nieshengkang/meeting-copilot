import type { HTMLAttributes } from 'react';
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
        strong && 'bg-border-hairline/80 dark:bg-subtle',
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
 * Screen P1: Main shell first-connect proportional 26% / 46% / 28% skeleton.
 * Prevents empty-workbench flicker while initial settings and backend connection settle.
 */
export function AppShellBootSkeleton({
  message = '正在同步本机配置与知识库列表（已保持三栏等高占位，加载完无跳动）',
}: {
  message?: string;
}) {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-live="polite"
      data-testid="app-shell-boot-skeleton"
      className="flex min-h-0 flex-1 flex-col gap-3 bg-canvas p-4"
    >
      {/* Top command bar proportional placeholder */}
      <div className="flex h-[52px] shrink-0 items-center justify-between rounded-[12px] border border-hairline bg-surface px-4">
        <div className="flex items-center gap-3">
          <Skeleton strong className="h-4 w-40 rounded-[5px]" />
          <Skeleton className="h-6 w-24 rounded-full" />
        </div>
        <div className="flex items-center gap-2">
          <Skeleton className="h-7 w-20 rounded-[8px]" />
          <Skeleton strong className="h-7 w-24 rounded-[8px]" />
        </div>
      </div>

      {/* Asymmetric 26% / 46% / 28% workbench columns matching MeetingPage (Figma Screen P1) */}
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 lg:grid-cols-12">
        <div className="flex flex-col gap-3 rounded-[12px] border border-hairline bg-surface p-3.5 lg:col-span-3">
          <div className="flex items-center justify-between">
            <span className="text-[11.5px] font-medium text-ink-muted">实时转写</span>
            <Skeleton className="h-3 w-12" />
          </div>
          {[0, 1, 2].map((i) => (
            <div key={i} className="space-y-2 rounded-[10px] bg-canvas p-3">
              <Skeleton strong className="h-3 w-24" />
              <Skeleton className="h-2.5 w-full" />
              <Skeleton className="h-2.5 w-4/5" />
            </div>
          ))}
        </div>

        <div className="flex flex-col gap-3 rounded-[12px] border border-hairline bg-surface p-4 lg:col-span-6">
          <div className="flex items-center justify-between">
            <span className="text-[11.5px] font-medium text-ink-muted">人话解释主栏</span>
            <Skeleton className="h-3.5 w-20 rounded-full" />
          </div>
          {[0, 1].map((i) => (
            <div
              key={i}
              className="space-y-3 rounded-[12px] border border-hairline bg-canvas/70 p-4"
            >
              <div className="flex items-center gap-2">
                <Skeleton strong className="h-3.5 w-28" />
                <Skeleton className="h-4 w-16 rounded-full" />
              </div>
              <SkeletonText lines={3} />
              <div className="flex gap-2 pt-1">
                <Skeleton className="h-6 w-28 rounded-full" />
                <Skeleton className="h-6 w-36 rounded-full" />
              </div>
            </div>
          ))}
        </div>

        <div className="flex flex-col gap-3 rounded-[12px] border border-hairline bg-surface p-3.5 lg:col-span-3">
          <div className="flex items-center justify-between">
            <span className="text-[11.5px] font-medium text-ink-muted">上下文与追问</span>
            <Skeleton className="h-3 w-10" />
          </div>
          <div className="space-y-2 rounded-[10px] bg-canvas p-3">
            <Skeleton strong className="h-3 w-28" />
            <SkeletonText lines={2} />
          </div>
          <div className="mt-auto rounded-[10px] border border-hairline bg-canvas p-3">
            <Skeleton className="h-9 w-full rounded-[8px]" />
          </div>
        </div>
      </div>

      {/* Screen P1 bottom live sync caption */}
      <div className="flex shrink-0 items-center justify-between gap-2 px-1 text-[11.5px] text-brand dark:text-brand-hover">
        <div className="flex items-center gap-2">
          <span className="h-2 w-2 shrink-0 rounded-full bg-brand animate-pulse" aria-hidden="true" />
          <span>{message}</span>
        </div>
      </div>
    </div>
  );
}

/**
 * Screen P3: Knowledge Base document list proportional skeleton (replaces bare spinner).
 */
export function DocumentListSkeleton({
  rows = 4,
  label = '正在加载文档列表…',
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
      className="space-y-2.5 rounded-[12px] border border-hairline bg-surface p-4 shadow-soft"
    >
      <div className="flex items-center justify-between pb-1">
        <span className="text-xs font-medium text-ink-secondary">{label}</span>
        <Skeleton className="h-3 w-20" />
      </div>
      {Array.from({ length: rows }).map((_, idx) => (
        <div
          key={idx}
          className="flex items-center justify-between gap-3 rounded-[10px] border border-hairline bg-canvas/55 px-3.5 py-3"
        >
          <div className="flex min-w-0 flex-1 items-center gap-3">
            <Skeleton strong className="h-7 w-7 shrink-0 rounded-[7px]" />
            <div className="min-w-0 flex-1 space-y-1.5">
              <Skeleton
                strong
                className={cn('h-3.5 rounded-[4px]', idx % 2 === 0 ? 'w-48' : 'w-36')}
              />
              <Skeleton className="h-2.5 w-28 rounded-[4px]" />
            </div>
          </div>
          <Skeleton className="h-5 w-14 shrink-0 rounded-full" />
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
  rows = 4,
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
      className="space-y-2.5 px-1 py-2"
    >
      <div className="px-2 text-[11px] font-medium text-ink-secondary">{label}</div>
      {Array.from({ length: rows }).map((_, idx) => (
        <div
          key={idx}
          className="space-y-2 rounded-[8px] border border-hairline bg-surface px-3.5 py-3"
        >
          <Skeleton strong className={cn('h-3.5', idx === 0 ? 'w-4/5' : 'w-2/3')} />
          <div className="flex items-center gap-2">
            <Skeleton className="h-2.5 w-16" />
            <Skeleton className="h-2.5 w-12" />
          </div>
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
}: {
  label?: string;
  bannerText?: string;
}) {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-live="polite"
      data-testid="history-detail-skeleton"
      className="space-y-3"
    >
      {bannerText ? (
        <div className="flex items-center gap-2 rounded-[10px] border border-callout-border bg-callout px-3.5 py-2.5 text-xs font-medium text-brand dark:text-brand-hover">
          <span className="h-2 w-2 shrink-0 rounded-full bg-brand" aria-hidden="true" />
          <span>{bannerText}</span>
        </div>
      ) : null}
      <div className="space-y-4 rounded-[12px] border border-hairline bg-surface px-[30px] py-[26px] shadow-card">
        <div className="flex items-center justify-between gap-3">
          <Skeleton strong className="h-5 w-56 rounded-[6px]" />
          <span className="text-xs text-ink-secondary">{label}</span>
        </div>
        <div className="flex gap-2">
          <Skeleton className="h-5 w-20 rounded-full" />
          <Skeleton className="h-5 w-24 rounded-full" />
        </div>
        <SkeletonText lines={4} />
        <div className="h-px w-full bg-hairline" aria-hidden="true" />
        <Skeleton strong className="h-4 w-36" />
        <SkeletonText lines={3} />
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
          <Skeleton className="h-[14px] w-24 rounded-[4px]" />
          <Skeleton strong className="h-[30px] w-28 rounded-[6px]" />
          <Skeleton className="h-[22px] w-36 rounded-[6px]" />
        </div>
      ))}
    </div>
  );
}

/**
 * Screen P5: Anti-Fake neutral stepped bar chart skeleton for Usage Insights.
 * Explicitly labeled as structural placeholder (never impersonates real billing data).
 */
const USAGE_SKELETON_BAR_HEIGHTS = [42, 64, 50, 78, 46, 68, 56];

export function UsageChartSkeleton({
  label = '正在聚合按日用量统计...',
}: {
  label?: string;
}) {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-live="polite"
      data-testid="usage-daily-loading"
      className="flex h-[184px] flex-col justify-between rounded-[10px] border border-hairline bg-canvas px-4 py-3"
    >
      <div className="flex items-center justify-between gap-2 text-xs">
        <span className="font-medium text-ink-secondary">{label}</span>
        <span className="text-[11px] text-ink-muted">骨架占位 · 非真实数值</span>
      </div>
      <div
        aria-hidden="true"
        className="flex flex-1 items-end justify-between gap-3 px-2 pt-3"
      >
        {USAGE_SKELETON_BAR_HEIGHTS.map((height, idx) => (
          <div key={idx} className="flex flex-1 flex-col items-center gap-1.5">
            <Skeleton
              strong
              className="w-full max-w-[34px] rounded-[5px]"
              style={{ height: `${height}px` }}
            />
            <Skeleton className="h-2 w-8 rounded-[3px]" />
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
