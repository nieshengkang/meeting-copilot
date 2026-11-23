import { Construction } from 'lucide-react';
import { Badge } from '../components/ui';

export interface PlaceholderPageProps {
  title: string;
  milestone: string;
  description: string;
  plannedItems: string[];
}

export function PlaceholderPage({
  title,
  milestone,
  description,
  plannedItems,
}: PlaceholderPageProps) {
  return (
    <div className="mx-auto max-w-3xl p-6">
      <div className="rounded-xl border border-hairline bg-surface p-8 shadow-soft">
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-subtle text-ink-secondary">
            <Construction className="h-6 w-6" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-lg font-semibold text-ink-primary">{title}</h1>
              <Badge variant="brand" size="md" shape="pill">
                计划于 {milestone} 交付
              </Badge>
            </div>
            <p className="mt-1 text-sm text-ink-secondary">{description}</p>
          </div>
        </div>

        <div className="mt-6 rounded-lg border border-hairline bg-subtle/60 p-4">
          <div className="text-xs font-semibold uppercase tracking-wide text-ink-muted">
            后续规划范围
          </div>
          <ul className="mt-2.5 space-y-2 text-sm text-ink-primary">
            {plannedItems.map((item) => (
              <li key={item} className="flex items-start gap-2">
                <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-brand" />
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}
