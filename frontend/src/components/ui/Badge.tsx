import { cva, type VariantProps } from 'class-variance-authority';
import * as React from 'react';
import { cn } from './cn';

export const badgeVariants = cva(
  'inline-flex items-center gap-1 font-medium transition-colors select-none',
  {
    variants: {
      variant: {
        default: 'bg-subtle text-ink-secondary border border-hairline',
        brand:
          'bg-brand-soft text-brand dark:text-brand-hover border border-brand/20',
        success:
          'bg-status-success/10 text-emerald-700 dark:text-emerald-300 border border-status-success/25',
        warning:
          'bg-status-warning/10 text-amber-700 dark:text-amber-300 border border-status-warning/25',
        danger:
          'bg-status-danger/10 text-rose-700 dark:text-rose-300 border border-status-danger/25',
        outline: 'bg-transparent text-ink-secondary border border-border-soft',
      },
      size: {
        sm: 'px-1.5 py-0.5 text-[11px] leading-4',
        md: 'px-2.5 py-0.5 text-xs leading-5',
      },
      shape: {
        rounded: 'rounded-md',
        pill: 'rounded-full',
      },
    },
    defaultVariants: {
      variant: 'default',
      size: 'md',
      shape: 'rounded',
    },
  },
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export const Badge = React.forwardRef<HTMLSpanElement, BadgeProps>(
  ({ className, variant, size, shape, ...props }, ref) => {
    return (
      <span
        ref={ref}
        className={cn(badgeVariants({ variant, size, shape }), className)}
        {...props}
      />
    );
  },
);
Badge.displayName = 'Badge';
