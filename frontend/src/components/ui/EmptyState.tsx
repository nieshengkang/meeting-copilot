import * as React from 'react';
import { cn } from './cn';

export interface EmptyStateProps {
  icon?: React.ReactNode;
  title: string;
  description?: string;
  action?: React.ReactNode;
  compact?: boolean;
  className?: string;
}

export function EmptyState({
  icon,
  title,
  description,
  action,
  compact = false,
  className,
}: EmptyStateProps) {
  return (
    <div
      className={cn(
        'flex flex-col items-center justify-center rounded-xl border border-dashed border-border-soft bg-surface/60 text-center',
        compact ? 'px-5 py-7' : 'px-6 py-12',
        className,
      )}
    >
      {icon ? (
        <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-xl bg-subtle text-ink-muted">
          {icon}
        </div>
      ) : null}
      <h3 className="text-sm font-semibold text-ink-primary">{title}</h3>
      {description ? (
        <p className="mt-1.5 max-w-sm text-xs leading-5 text-ink-secondary">
          {description}
        </p>
      ) : null}
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}
