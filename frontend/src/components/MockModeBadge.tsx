import { FlaskConical } from 'lucide-react';

export interface MockModeBadgeProps {
  compact?: boolean;
  className?: string;
}

/**
 * Anti-Fake indicator required by Contract 01 §3.5 & AGENTS.md.
 * Displayed prominently whenever provider === 'mock' or connectivity test returns is_mock: true.
 */
export function MockModeBadge({ compact = false, className = '' }: MockModeBadgeProps) {
  return (
    <span
      data-testid="mock-mode-badge"
      className={`inline-flex items-center gap-1.5 rounded-full border border-amber-400 bg-amber-100 font-semibold text-amber-900 ${
        compact ? 'px-2.5 py-0.5 text-xs' : 'px-3 py-1 text-xs'
      } ${className}`}
      title="当前处于 Mock 模拟模式，响应由本地模拟 Provider 生成，并非真实云端服务连通"
    >
      <FlaskConical className="h-3.5 w-3.5 shrink-0 text-amber-700" />
      <span>模拟模式（非真实云端）</span>
    </span>
  );
}
