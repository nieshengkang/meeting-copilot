import { useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, Keyboard, RotateCcw } from 'lucide-react';
import { toast } from 'sonner';
import { getCopilotBridge } from '../../services/bridgeClient';
import type { GlobalShortcutId, GlobalShortcutStatus } from '../../types/bridge';
import { Badge, Button, cn } from '../ui';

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
      className="rounded-2xl border border-hairline bg-surface p-5 shadow-card"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Keyboard className="h-4 w-4 text-brand dark:text-brand-hover" />
          <h2 className="text-[15px] font-semibold text-ink-primary">
            全局快捷键（焦点在腾讯会议时同样生效）
          </h2>
        </div>
        <Button
          variant="secondary"
          size="xs"
          data-testid="reset-global-shortcuts-btn"
          disabled={saving}
          onClick={handleReset}
        >
          <RotateCcw className="h-3 w-3" />
          <span>恢复默认</span>
        </Button>
      </div>
      <p className="mt-1 text-xs text-ink-muted">
        点击任意快捷键即可重新录入组合键（需包含 Alt / Ctrl / Shift 修饰键，按 Esc 取消）。系统自动检测占用冲突。
      </p>

      <div className="mt-3.5 space-y-1.5">
        {items.map((item) => {
          const isRecording = recordingId === item.id;
          return (
            <div
              key={item.id}
              data-testid={`global-shortcut-row-${item.id}`}
              className={cn(
                'flex flex-wrap items-center justify-between gap-2 rounded-xl border px-3 py-2.5 text-xs transition-colors',
                item.conflict
                  ? 'border-status-danger/35 bg-status-danger/5'
                  : 'border-transparent hover:border-hairline hover:bg-canvas/70',
              )}
            >
              <div className="min-w-0">
                <div className="font-medium text-ink-primary">{item.label}</div>
                {item.conflict ? (
                  <div className="mt-0.5 text-[11px] text-status-danger">
                    已被其他程序占用，请点击右侧按钮重新录入
                  </div>
                ) : null}
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  data-testid={`record-shortcut-${item.id}`}
                  disabled={saving}
                  onClick={() => setRecordingId(isRecording ? null : item.id)}
                  className={cn(
                    'rounded-lg border px-2.5 py-1 font-mono text-[11px] font-semibold shadow-soft transition-colors',
                    isRecording
                      ? 'border-brand bg-brand-soft text-brand ring-2 ring-brand/25 dark:text-brand-hover'
                      : item.conflict
                        ? 'border-status-danger/40 bg-surface text-status-danger hover:border-status-danger'
                        : 'border-border-soft bg-surface text-ink-primary hover:border-brand/40',
                  )}
                >
                  {isRecording ? '请按下组合键…' : item.accelerator}
                </button>

                {item.conflict ? (
                  <Badge
                    variant="danger"
                    size="sm"
                    shape="pill"
                    data-testid={`shortcut-conflict-${item.id}`}
                  >
                    <AlertTriangle className="h-3 w-3" />
                    <span>冲突</span>
                  </Badge>
                ) : (
                  <Badge variant="success" size="sm" shape="pill">
                    <CheckCircle2 className="h-3 w-3" />
                    <span>生效</span>
                  </Badge>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
