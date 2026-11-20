import { Construction } from 'lucide-react';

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
      <div className="rounded-xl border border-slate-200 bg-white p-8 shadow-sm">
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-slate-100 text-slate-600">
            <Construction className="h-6 w-6" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-lg font-bold text-slate-900">{title}</h1>
              <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-semibold text-indigo-700">
                计划于 {milestone} 交付
              </span>
            </div>
            <p className="mt-1 text-sm text-slate-600">{description}</p>
          </div>
        </div>

        <div className="mt-6 rounded-lg border border-slate-100 bg-slate-50 p-4">
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            后续里程碑规划范围
          </div>
          <ul className="mt-2.5 space-y-2 text-sm text-slate-700">
            {plannedItems.map((item) => (
              <li key={item} className="flex items-start gap-2">
                <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-indigo-500" />
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}
