import { useEffect, useState } from 'react';
import { AlertTriangle, RotateCcw } from 'lucide-react';
import { toast } from 'sonner';
import { getCopilotBridge } from '../../services/bridgeClient';
import type { GlobalShortcutId, GlobalShortcutStatus } from '../../types/bridge';
import { cn } from '../ui';

const FALLBACK_SHORTCUTS: GlobalShortcutStatus[] = [
  {
    id: 'toggle_floating',
    label: '显示 / 隐藏悬浮窗',
    accelerator: 'Alt+Shift+M',
    registered: true,
    conflict: false,
  },
  {
    id: 'toggle_recording',
    label: '开始 / 暂停 / 继续记录',
    accelerator: 'Alt+Shift+R',
    registered: true,
    conflict: false,
  },
  {
    id: 'explain_now',
    label: '立即解释当前这段',
    accelerator: 'Alt+Shift+E',
    registered: true,
    conflict: false,
  },
  {
    id: 'focus_ask',
    label: '呼出悬浮窗并聚焦追问',
    accelerator: 'Alt+Shift+Q',
    registered: true,
    conflict: false,
  },
  {
    id: 'bookmark_latest',
    label: '盲操标记最新卡片「没听懂 / 重点」',
    accelerator: 'Alt+Shift+B',
    registered: true,
    conflict: false,
  },
  {
    id: 'boss_hide',
    label: '老板键（瞬间隐藏全部窗口）',
    accelerator: 'Alt+Shift+H',
    registered: true,
    conflict: false,
  },
];

export function formatKeyboardEventToAccelerator(event: KeyboardEvent): string | null {
  const key = event.key;
  if (
    key === 'Control' ||
    key === 'Shift' ||
    key === 'Alt' ||
    key === 'Meta' ||
    key === 'Escape'
  ) {
    return null;
  }
  const mods: string[] = [];
  if (event.ctrlKey || event.metaKey) mods.push('CommandOrControl');
  if (event.altKey) mods.push('Alt');
  if (event.shiftKey) mods.push('Shift');
  if (mods.length === 0) {
    return null;
  }
  const normalizedKey =
    key.length === 1 ? key.toUpperCase() : key.startsWith('Arrow') ? key.slice(5) : key;
  return [...mods, normalizedKey].join('+');
}

export function GlobalShortcutsCard() {
  const [items, setItems] = useState<GlobalShortcutStatus[]>(FALLBACK_SHORTCUTS);
  const [recordingId, setRecordingId] = useState<GlobalShortcutId | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const bridge = getCopilotBridge();
    if (!bridge?.getGlobalShortcuts) {
      return;
    }
    let cancelled = false;
    void bridge
      .getGlobalShortcuts()
      .then((res) => {
        if (!cancelled && Array.isArray(res) && res.length > 0) {
          setItems(res);
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!recordingId || typeof window === 'undefined') {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      event.preventDefault();
      event.stopPropagation();
      if (event.key === 'Escape') {
        setRecordingId(null);
        return;
      }
      const accelerator = formatKeyboardEventToAccelerator(event);
      if (!accelerator) {
        return;
      }
      const targetId = recordingId;
      setRecordingId(null);
      const bridge = getCopilotBridge();
      if (!bridge?.setGlobalShortcuts) {
        setItems((prev) =>
          prev.map((item) =>
            item.id === targetId
              ? { ...item, accelerator, registered: true, conflict: false }
              : item,
          ),
        );
        return;
      }
      setSaving(true);
      void bridge
        .setGlobalShortcuts({ [targetId]: accelerator })
        .then((next) => {
          setItems(next);
          const updated = next.find((s) => s.id === targetId);
          if (updated?.conflict) {
            toast.warning(`快捷键 ${accelerator} 已被系统或其他程序占用，请换一组组合键`);
          } else {
            toast.success(`全局快捷键已更新为 ${accelerator}`);
          }
        })
        .catch(() => {
          toast.error('更新全局快捷键失败');
        })
        .finally(() => setSaving(false));
    };
    window.addEventListener('keydown', handleKeyDown, true);
    return () => window.removeEventListener('keydown', handleKeyDown, true);
  }, [recordingId]);

  const handleReset = () => {
    const bridge = getCopilotBridge();
    if (!bridge?.resetGlobalShortcuts) {
      setItems(FALLBACK_SHORTCUTS);
      return;
    }
    setSaving(true);
    void bridge
      .resetGlobalShortcuts()
      .then((next) => {
        setItems(next);
        toast.success('已恢复全部默认全局快捷键');
      })
      .catch(() => {
        toast.error('恢复默认快捷键失败');
      })
      .finally(() => setSaving(false));
  };

  return (
    <section
      data-testid="global-shortcuts-card"
      className="overflow-hidden rounded-[12px] border border-hairline bg-surface shadow-card"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline px-[24px] py-[16px]">
        <div>
          <h2 className="text-[15.5px] font-bold leading-[22px] text-ink-primary">
            系统级全局快捷键与 OS 冲突检测
          </h2>
          <p className="mt-0.5 text-[12px] text-ink-secondary">
            焦点在腾讯会议时同样生效；点击右侧键帽重新录入组合键（按 Esc 取消）。
          </p>
        </div>
        <button
          type="button"
          data-testid="reset-global-shortcuts-btn"
          disabled={saving}
          onClick={handleReset}
          className="inline-flex items-center gap-1.5 rounded-[8px] border border-border-soft bg-surface px-[12px] py-[6px] text-[12.5px] font-medium leading-[18px] text-ink-primary transition-colors hover:bg-subtle disabled:cursor-not-allowed disabled:opacity-50"
        >
          <RotateCcw className="h-3 w-3" />
          <span>恢复默认</span>
        </button>
      </div>

      <div className="divide-y divide-hairline">
        {items.map((item) => {
          const isRecording = recordingId === item.id;
          return (
            <div
              key={item.id}
              data-testid={`global-shortcut-row-${item.id}`}
              className={cn(
                'flex flex-wrap items-center justify-between gap-3 px-[24px] py-[13px] transition-colors',
                item.conflict
                  ? 'bg-danger-soft'
                  : 'bg-surface hover:bg-subtle/45',
              )}
            >
              <div className="min-w-0">
                <div className="text-[13.5px] font-medium leading-[19px] text-ink-primary">
                  {item.label}
                </div>
                {item.conflict ? (
                  <div className="mt-0.5 text-[11.5px] text-status-danger">
                    已被其他程序占用，请点击右侧键帽重新录入
                  </div>
                ) : null}
              </div>

              <div className="flex shrink-0 items-center gap-[12px]">
                <button
                  type="button"
                  data-testid={`record-shortcut-${item.id}`}
                  disabled={saving}
                  onClick={() => setRecordingId(isRecording ? null : item.id)}
                  className={cn(
                    'rounded-[6px] border px-[10px] py-[4px] font-mono text-[12px] font-medium leading-[17px] transition-colors',
                    isRecording
                      ? 'border-brand bg-brand-soft text-brand ring-2 ring-brand/25 dark:text-brand-hover'
                      : item.conflict
                        ? 'border-status-danger/50 bg-surface text-status-danger hover:border-status-danger'
                        : 'border-border-soft bg-canvas text-ink-primary hover:border-brand/40',
                  )}
                >
                  {isRecording
                    ? '请按下组合键…'
                    : item.accelerator.replace(/\+/g, ' + ')}
                </button>

                {item.conflict ? (
                  <span
                    data-testid={`shortcut-conflict-${item.id}`}
                    className="inline-flex w-[74px] items-center justify-center gap-[4px] text-[11.5px] font-medium text-status-danger"
                  >
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                    <span>热键冲突</span>
                  </span>
                ) : (
                  <span className="inline-flex w-[74px] items-center justify-center gap-[5px] rounded-[5px] bg-success-soft px-[8px] py-[2px] text-[11px] font-medium leading-[16px] text-status-success">
                    <span className="h-[6px] w-[6px] rounded-full bg-status-success" />
                    <span>已生效</span>
                  </span>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
