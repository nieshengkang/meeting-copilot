import { BookOpen, History, Mic, Settings, ShieldCheck } from 'lucide-react';

export type NavTab = 'meeting' | 'knowledge' | 'history' | 'settings';

export interface SidebarProps {
  activeTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
}

const NAV_ITEMS: Array<{
  id: NavTab;
  label: string;
  badge?: string;
  icon: typeof Mic;
}> = [
  { id: 'meeting', label: '会议实时', badge: 'M3', icon: Mic },
  { id: 'knowledge', label: '知识库', badge: 'M2', icon: BookOpen },
  { id: 'history', label: '历史会议', badge: 'M5', icon: History },
  { id: 'settings', label: '系统设置', icon: Settings },
];

export function Sidebar({ activeTab, onSelectTab }: SidebarProps) {
  return (
    <aside className="flex w-56 shrink-0 flex-col border-r border-slate-200 bg-white">
      <div className="flex items-center gap-2.5 border-b border-slate-200 px-4 py-4">
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-600 text-white shadow-sm">
          <ShieldCheck className="h-5 w-5" />
        </div>
        <div className="min-w-0">
          <div className="truncate text-sm font-bold text-slate-900">Meeting Copilot</div>
          <div className="truncate text-xs text-slate-500">会议需求评审助手</div>
        </div>
      </div>

      <nav className="flex-1 space-y-1 p-3" aria-label="主导航">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active = activeTab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => onSelectTab(item.id)}
              className={`flex w-full items-center justify-between rounded-lg px-3 py-2.5 text-sm font-medium transition-colors ${
                active
                  ? 'bg-indigo-50 text-indigo-700'
                  : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
              }`}
            >
              <span className="flex items-center gap-2.5">
                <Icon
                  className={`h-4 w-4 ${active ? 'text-indigo-600' : 'text-slate-400'}`}
                />
                <span>{item.label}</span>
              </span>
              {item.badge ? (
                <span
                  className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                    active
                      ? 'bg-indigo-100 text-indigo-700'
                      : 'bg-slate-100 text-slate-500'
                  }`}
                >
                  {item.badge}
                </span>
              ) : null}
            </button>
          );
        })}
      </nav>

      <div className="border-t border-slate-200 px-4 py-3 text-[11px] text-slate-500">
        <div>里程碑：M4 MVP 可用</div>
        <div className="mt-0.5 text-slate-400">仅本地 127.0.0.1 通信</div>
      </div>
    </aside>
  );
}
