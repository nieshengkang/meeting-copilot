import type { ReactNode } from 'react';
import { cn } from '../ui';

export interface SettingsPageHeaderProps {
  title: string;
  description: string;
  actions?: ReactNode;
  badge?: ReactNode;
}

/**
 * Shared top header for right-side Settings detail views.
 * Keeps every category aligned to: title + single-line description + optional compact action.
 */
export function SettingsPageHeader({
  title,
  description,
  actions,
  badge,
}: SettingsPageHeaderProps) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-4 pb-1">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-[26px] font-semibold leading-[36px] tracking-[-0.015em] text-ink-primary">
            {title}
          </h2>
          {badge}
        </div>
        <p className="mt-1.5 text-sm leading-[22px] text-ink-secondary">
          {description}
        </p>
      </div>
      {actions ? (
        <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>
      ) : null}
    </div>
  );
}

export interface SettingsSurfaceProps {
  children: ReactNode;
  className?: string;
  'data-testid'?: string;
}

/**
 * Single flat enterprise surface container (max 1 card layer per view).
 * Uses hairline border and spacing/dividers instead of nested cards or heavy shadows.
 */
export function SettingsSurface({
  children,
  className,
  'data-testid': testId,
}: SettingsSurfaceProps) {
  return (
    <section
      data-testid={testId}
      className={cn(
        'space-y-6',
        className,
      )}
    >
      {children}
    </section>
  );
}

export interface SettingsGroupProps {
  title?: string;
  description?: ReactNode;
  badge?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  contentClassName?: string;
  'data-testid'?: string;
}

/**
 * Section block inside a SettingsSurface, separated by 1px hairline and 16px/24px spacing.
 */
export function SettingsGroup({
  title,
  description,
  badge,
  actions,
  children,
  className,
  contentClassName,
  'data-testid': testId,
}: SettingsGroupProps) {
  const hasHeader = Boolean(title || description || actions || badge);
  return (
    <div
      data-testid={testId}
      className={cn('min-w-0', className)}
    >
      {hasHeader ? (
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 flex-1">
            {title || badge ? (
              <div className="flex flex-wrap items-center gap-2">
                {title ? (
                  <h3 className="text-base font-semibold leading-6 text-ink-primary">
                    {title}
                  </h3>
                ) : null}
                {badge}
              </div>
            ) : null}
            {description ? (
              <p className="mt-1 text-[12px] leading-[18px] text-ink-secondary">
                {description}
              </p>
            ) : null}
          </div>
          {actions ? (
            <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>
          ) : null}
        </div>
      ) : null}
      <div className={cn(hasHeader ? 'mt-3' : '', contentClassName)}>
        {children}
      </div>
    </div>
  );
}

export interface SettingsRowProps {
  label: ReactNode;
  description?: ReactNode;
  htmlFor?: string;
  control: ReactNode;
  align?: 'center' | 'start';
  className?: string;
  controlClassName?: string;
  'data-testid'?: string;
}

/**
 * Standard horizontal setting row: left label + concise helper, right-aligned control.
 */
export function SettingsRow({
  label,
  description,
  htmlFor,
  control,
  align = 'center',
  className,
  controlClassName,
  'data-testid': testId,
}: SettingsRowProps) {
  return (
    <div
      data-testid={testId}
      className={cn(
        'flex flex-col gap-2.5 py-3.5 sm:flex-row sm:justify-between sm:gap-6',
        align === 'start' ? 'sm:items-start' : 'sm:items-center',
        className,
      )}
    >
      <div className="min-w-0 flex-1">
        {htmlFor ? (
          <label
            htmlFor={htmlFor}
            className="block text-sm font-medium leading-[21px] text-ink-primary"
          >
            {label}
          </label>
        ) : (
          <div className="text-sm font-medium leading-[21px] text-ink-primary">
            {label}
          </div>
        )}
        {description ? (
          <p className="mt-1 text-[13px] leading-5 text-ink-secondary">
            {description}
          </p>
        ) : null}
      </div>
      <div
        className={cn(
          'flex min-w-0 flex-wrap items-center gap-2 sm:justify-end',
          controlClassName,
        )}
      >
        {control}
      </div>
    </div>
  );
}

export interface SettingsKeyValueRowProps {
  label: ReactNode;
  value: ReactNode;
  title?: string;
  mono?: boolean;
  className?: string;
}

/**
 * Read-only hairline key-value row for diagnostics and environment readouts.
 */
export function SettingsKeyValueRow({
  label,
  value,
  title,
  mono = false,
  className,
}: SettingsKeyValueRowProps) {
  return (
    <div
      className={cn(
        'flex items-center justify-between gap-6 py-2.5 text-[12.5px] leading-[18px]',
        className,
      )}
    >
      <dt className="shrink-0 text-ink-secondary">{label}</dt>
      <dd
        title={title}
        className={cn(
          'min-w-0 truncate text-right text-ink-primary',
          mono && 'tabular-nums-strict font-mono text-[12px]',
        )}
      >
        {value}
      </dd>
    </div>
  );
}

export interface SettingsNoticeStripProps {
  tone: 'info' | 'success' | 'warning' | 'danger';
  icon?: ReactNode;
  children: ReactNode;
  className?: string;
  role?: 'status' | 'alert';
  'data-testid'?: string;
}

const NOTICE_TONE_CLASS: Record<SettingsNoticeStripProps['tone'], string> = {
  info: 'bg-callout text-ink-secondary',
  success: 'bg-success-soft text-status-success',
  warning: 'bg-warning-soft text-status-warning',
  danger: 'bg-danger-soft text-status-danger',
};

/**
 * Flat tinted notice bar without nested outer borders (avoids box-in-box clutter).
 */
export function SettingsNoticeStrip({
  tone,
  icon,
  children,
  className,
  role,
  'data-testid': testId,
}: SettingsNoticeStripProps) {
  return (
    <div
      data-testid={testId}
      role={role}
      className={cn(
        'flex items-start gap-2 rounded-[8px] px-3.5 py-2.5 text-[12px] leading-[18px]',
        NOTICE_TONE_CLASS[tone],
        className,
      )}
    >
      {icon ? <span className="mt-[2px] shrink-0">{icon}</span> : null}
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

export interface SettingsSegmentedOption<T extends string> {
  value: T;
  label: ReactNode;
  testId?: string;
}

export interface SettingsSegmentedProps<T extends string> {
  value: T;
  options: ReadonlyArray<SettingsSegmentedOption<T>>;
  onChange: (value: T) => void;
  ariaLabel: string;
  className?: string;
}

/**
 * Flat enterprise segmented control (no nested heavy cards or glowing rings).
 */
export function SettingsSegmented<T extends string>({
  value,
  options,
  onChange,
  ariaLabel,
  className,
}: SettingsSegmentedProps<T>) {
  return (
    <div
      role="group"
      aria-label={ariaLabel}
      className={cn(
        'inline-flex flex-wrap items-center gap-[2px] rounded-[8px] bg-subtle p-[3px]',
        className,
      )}
    >
      {options.map((opt) => {
        const active = value === opt.value;
        return (
          <button
            key={opt.value}
            type="button"
            data-testid={opt.testId}
            aria-pressed={active}
            onClick={() => onChange(opt.value)}
            className={cn(
              'inline-flex h-[28px] items-center gap-1.5 whitespace-nowrap rounded-[6px] px-3 text-[12.5px] leading-[18px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40',
              active
                ? 'bg-surface font-medium text-brand shadow-soft'
                : 'font-normal text-ink-secondary hover:text-ink-primary',
            )}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}

/**
 * Unified keyboard keycap chip shared by global and in-app shortcut lists.
 */
export function SettingsKeyCap({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <kbd
      className={cn(
        'inline-flex h-[24px] items-center rounded-[6px] border border-border-soft bg-surface px-2 font-sans text-[13px] shadow-soft font-medium leading-none text-ink-primary',
        className,
      )}
    >
      {children}
    </kbd>
  );
}

export const SETTINGS_SELECT_CLASS =
  'h-[38px] w-full max-w-full rounded-lg border border-border-soft bg-surface px-3 text-sm text-ink-primary transition-colors hover:border-brand/40 focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 sm:w-[min(28vw,350px)]';

export function SettingsTabs<T extends string>({ options, value, onChange, label }: {
  options: readonly (readonly [T, string])[];
  value: T;
  onChange: (id: T) => void;
  label: string;
}) {
  return (
    <div className="flex gap-6 border-b border-hairline" role="group" aria-label={label}>
      {options.map(([id, name]) => (
        <button
          key={id}
          type="button"
          aria-pressed={value === id}
          onClick={() => onChange(id)}
          className={cn(
            '-mb-px border-b-2 py-3 text-sm font-medium transition-colors focus-visible:outline-brand',
            id === value ? 'border-brand text-brand' : 'border-transparent text-ink-muted hover:text-ink-primary',
          )}
        >
          {name}
        </button>
      ))}
    </div>
  );
}
