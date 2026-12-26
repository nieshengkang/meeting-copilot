import { useEffect, useState } from 'react';
import { RotateCcw } from 'lucide-react';
import { toast } from 'sonner';
import { getCopilotBridge } from '../../services/bridgeClient';
import type { GlobalShortcutId, GlobalShortcutStatus } from '../../types/bridge';
import { Button, Dialog, DialogContent, DialogHeader, DialogDescription, DialogTitle, DialogFooter, cn } from '../ui';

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
    label: '标记最新卡片为重点',
    accelerator: 'Alt+Shift+B',
    registered: true,
    conflict: false,
  },
  {
    id: 'boss_hide',
    label: '快速隐藏全部窗口',
    accelerator: 'Alt+Shift+H',
    registered: true,
    conflict: false,
  },
];

export function formatKeyboardEventToAccelerator(
  event: KeyboardEvent,
): string | null {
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
    key.length === 1
      ? key.toUpperCase()
      : key.startsWith('Arrow')
        ? key.slice(5)
        : key;
  return [...mods, normalizedKey].join('+');
}

export interface GlobalShortcutsCardProps {
  /** When embedded inside AppearanceSettingsPanel's single SettingsSurface, omits its outer card border. */
  embedded?: boolean;
}

export function GlobalShortcutsCard({
  embedded = false,
}: GlobalShortcutsCardProps = {}) {
  const [items, setItems] = useState<GlobalShortcutStatus[]>(FALLBACK_SHORTCUTS);
  const [recordingId, setRecordingId] = useState<GlobalShortcutId | null>(null);
  const [saving, setSaving] = useState(false);
  const recording = items.find((item) => item.id === recordingId);
  const bridgeReady = Boolean(getCopilotBridge()?.setGlobalShortcuts);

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
      if (!event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey && ['Tab', 'Enter', ' '].includes(event.key)) return;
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
      if (!bridge?.setGlobalShortcuts) return;
      setSaving(true);
      void bridge
        .setGlobalShortcuts({ [targetId]: accelerator })
        .then((next) => {
          setItems(next);
          const updated = next.find((s) => s.id === targetId);
          if (updated?.conflict) {
            setRecordingId(targetId);
            toast.warning(
              `快捷键 ${accelerator} 已被系统或其他程序占用，请换一组组合键`,
            );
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

  const innerContent = (
    <>
      <div
        className={cn(
          'flex flex-wrap items-start justify-between gap-4',
          embedded ? 'pb-1' : 'border-b border-hairline px-6 py-4',
        )}
      >
        <div className="min-w-0 flex-1">
          <h3 className="text-base font-semibold leading-6 text-ink-primary">
            全局快捷键
          </h3>
          <p className="mt-1 text-[12px] leading-[18px] text-ink-secondary">
            {bridgeReady ? '在其他应用中同样生效。点击键帽录入，按 Esc 取消。' : '这里展示默认按键组合，请在桌面客户端中修改。'}
          </p>
        </div>
        <Button
          variant="secondary"
          size="xs"
          data-testid="reset-global-shortcuts-btn"
          disabled={saving || !getCopilotBridge()?.resetGlobalShortcuts}
          onClick={handleReset}
        >
          <RotateCcw className="h-3 w-3" />
          <span>恢复默认</span>
        </Button>
      </div>

      <div className={cn('divide-y divide-hairline', embedded ? '!mt-2' : '')}>
        {items.map((item) => {
          const isRecording = recordingId === item.id;
          return (
            <div
              key={item.id}
              data-testid={`global-shortcut-row-${item.id}`}
              className={cn(
                'flex flex-wrap items-center justify-between gap-3 py-2.5 transition-colors',
                embedded ? '' : 'px-6',
                item.conflict ? 'bg-danger-soft/50' : '',
              )}
            >
              <div className="min-w-0 flex-1">
                <div className="text-[13px] font-medium leading-[19px] text-ink-primary">
                  {item.label}
                </div>
                {item.conflict ? (
                  <div className="mt-0.5 text-[11.5px] text-status-danger">
                    已被其他程序占用，请点击右侧键帽重新录入
                  </div>
                ) : null}
              </div>

              <div className="flex shrink-0 items-center gap-3">
                <button
                  type="button"
                  data-testid={`record-shortcut-${item.id}`}
                  aria-label={`修改快捷键，${item.label}，${item.accelerator}`}
                  disabled={saving || !bridgeReady}
                  onClick={() => setRecordingId(isRecording ? null : item.id)}
                  className={cn(
                    'inline-flex h-[26px] items-center gap-1.5 rounded-[6px] text-[13px] font-medium leading-none transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/30',
                    isRecording
                      ? 'border-brand bg-brand-soft text-brand'
                      : item.conflict
                        ? 'border-border-danger-soft bg-surface text-status-danger hover:border-status-danger'
                        : 'text-ink-secondary hover:text-brand',
                  )}
                >
                  {isRecording
                    ? '请按下组合键…'
                    : item.accelerator.split('+').map(part => <kbd key={part} className="rounded-md border border-border-soft bg-surface px-2 py-1.5 font-sans shadow-soft">{part}</kbd>)}
                </button>

                {item.conflict ? (
                  <span
                    data-testid={`shortcut-conflict-${item.id}`}
                    className="inline-flex min-w-[66px] items-center justify-center gap-1.5 rounded-[5px] bg-danger-soft px-2 py-[3px] text-[11px] font-medium leading-[14px] text-status-danger"
                  >
                    <span
                      className="h-[6px] w-[6px] shrink-0 rounded-full bg-status-danger"
                      aria-hidden="true"
                    />
                    <span>热键冲突</span>
                  </span>
                ) : null}
              </div>
            </div>
          );
        })}
      </div>
      <Dialog open={Boolean(recording)} onOpenChange={(open) => { if (!open) setRecordingId(null); }}>
        <DialogContent className="max-w-[488px]">
          <DialogHeader>
            <DialogTitle>修改全局快捷键</DialogTitle>
            <DialogDescription>{recording?.label}</DialogDescription>
          </DialogHeader>
          <div className={cn(
            'rounded-xl border bg-subtle p-6 text-center',
            recording?.conflict ? 'border-status-danger' : 'border-brand',
          )}>
            <kbd className="text-lg font-semibold">{recording?.accelerator.replace(/\+/g, ' + ')}</kbd>
            <p className="mt-3 text-[13px] text-ink-secondary">按下新的组合键后立即注册，按 Esc 退出。</p>
          </div>
          {recording?.conflict ? (
            <p role="alert" className="rounded-lg bg-danger-soft p-3 text-sm text-status-danger">
              该组合键已被占用，尚未生效。请更换组合键。
            </p>
          ) : null}
          <DialogFooter>
            <Button onClick={() => setRecordingId(null)}>关闭</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );

  if (embedded) {
    return <div data-testid="global-shortcuts-card">{innerContent}</div>;
  }

  return (
    <section
      data-testid="global-shortcuts-card"
      className="overflow-hidden rounded-[12px] border border-hairline bg-surface"
    >
      {innerContent}
    </section>
  );
}
