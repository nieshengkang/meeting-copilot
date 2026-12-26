import { cva, type VariantProps } from 'class-variance-authority';
import * as React from 'react';
import { cn } from './cn';

export const buttonVariants = cva(
  'inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-lg text-sm font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 focus-visible:ring-offset-1 focus-visible:ring-offset-surface disabled:pointer-events-none disabled:opacity-50 select-none',
  {
    variants: {
      variant: {
        primary: 'bg-brand text-white shadow-sm hover:brightness-95 active:opacity-95',
        secondary:
          'border border-border-soft bg-surface text-ink-primary shadow-sm hover:bg-subtle',
        subtle: 'bg-subtle text-ink-primary hover:bg-subtle/80',
        ghost: 'text-ink-secondary hover:bg-subtle hover:text-ink-primary',
        outline:
          'border border-hairline bg-transparent text-ink-primary hover:bg-subtle',
        danger:
          'bg-status-danger text-white shadow-sm hover:opacity-90 dark:bg-[#c73242] active:opacity-95',
        'danger-soft':
          'border border-status-danger/25 bg-status-danger/10 text-status-danger hover:bg-status-danger/15',
      },
      size: {
        xs: 'h-7 px-2.5 text-xs rounded-md',
        sm: 'h-[30px] px-3 text-xs',
        md: 'h-9 px-3.5 text-sm',
        lg: 'h-10 px-4 text-sm',
        icon: 'h-9 w-9 p-0',
        'icon-sm': 'h-[30px] w-[30px] p-0',
      },
    },
    defaultVariants: {
      variant: 'secondary',
      size: 'md',
    },
  },
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, type = 'button', ...props }, ref) => {
    return (
      <button
        ref={ref}
        type={type}
        className={cn(buttonVariants({ variant, size }), className)}
        {...props}
      />
    );
  },
);
Button.displayName = 'Button';
