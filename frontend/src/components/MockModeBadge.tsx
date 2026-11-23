import { FlaskConical } from 'lucide-react';
import { cn } from './ui/cn';

export interface MockModeBadgeProps {
  compact?: boolean;
  label?: string;
  className?: string;
}

/**
 * Anti-Fake indicator required by Contract 01 §3.5, Contract 02 §2.3 & AGENTS.md.
 * Displayed whenever provider === 'mock' or API responses return is_mock: true.
 */
export function MockModeBadge({
  compact = false,
  label = '模拟模式（非真实云端）',
  className = '',
}: MockModeBadgeProps) {
  return (
    <span
      data-testid="mock-mode-badge"
      className={cn(
        'inline-flex items-center gap-1.5 rounded-full border border-status-warning/35 bg-status-warning/10 font-medium text-amber-800 dark:border-status-warning/40 dark:bg-status-warning/15 dark:text-amber-200',
        compact ? 'px-2.5 py-0.5 text-xs' : 'px-3 py-1 text-xs',
        className,
      )}
      title="当前处于演示（模拟）模式，响应由本地模拟服务生成，并非真实云端服务连通"
    >
      <FlaskConical className="h-3.5 w-3.5 shrink-0 text-status-warning" />
      <span>{label}</span>
    </span>
  );
}
