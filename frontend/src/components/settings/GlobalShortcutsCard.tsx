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
    registered: false,
    conflict: false,
  },
  {
    id: 'toggle_recording',
    label: '开始 / 暂停 / 继续记录',
    accelerator: 'Alt+Shift+R',
    registered: false,
    conflict: false,
  },
  {
    id: 'explain_now',
    label: '立即解释当前新增发言',
    accelerator: 'Alt+Shift+E',
    registered: false,
    conflict: false,
  },
  {
    id: 'focus_ask',
    label: '呼出悬浮窗并聚焦追问',
    accelerator: 'Alt+Shift+Q',
    registered: false,
    conflict: false,
  },
  {
    id: 'bookmark_latest',
    label: '标记或取消最新卡片的重点标记',
    accelerator: 'Alt+Shift+B',
    registered: false,
    conflict: false,
  },
  {
    id: 'boss_hide',
    label: '快速隐藏全部窗口',
    accelerator: 'Alt+Shift+H',
    registered: false,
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
  const [shortcuts, setShortcuts] = useState<GlobalShortcutStatus[] | 'loading' | 'error'>('loading');
  const [recordingId, setRecordingId] = useState<GlobalShortcutId | null>(null);
  const [saving, setSaving] = useState(false);
  const bridge = getCopilotBridge();
  const loaded = Array.isArray(shortcuts);
  const items = loaded ? shortcuts : FALLBACK_SHORTCUTS;
  const recording = items.find((item) => item.id === recordingId);
  const canRecord = loaded && Boolean(bridge?.setGlobalShortcuts);
  const canReset = loaded && Boolean(bridge?.resetGlobalShortcuts);

  useEffect(() => {
    const readShortcuts = bridge?.getGlobalShortcuts;
    if (!readShortcuts) return;
    let cancelled = false;
    void Promise.resolve()
      .then(readShortcuts)
      .then((res) => {
        if (!cancelled) {
          setShortcuts(Array.isArray(res) && res.length > 0 ? res : 'error');
        }
      })
      .catch(() => {
        if (!cancelled) setShortcuts('error');
      });
    return () => {
      cancelled = true;
    };
  }, [bridge]);

  useEffect(() => {
    if (!recordingId || typeof window === 'undefined') {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (!event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey &&
          ['Tab', 'Enter', ' '].includes(event.key)) return;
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
          const updated = next.find((s) => s.id === targetId);
          if (!updated) {
            toast.error('未能确认快捷键的注册结果');
            return;
          }
          setShortcuts(next);
          if (updated.conflict) {
            setRecordingId(targetId);
            toast.warning(
              `快捷键 ${accelerator} 已被系统或其他程序占用，请换一组组合键`,
            );
          } else if (!updated.registered) {
            toast.error('快捷键未生效，请重新录入');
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
    if (!bridge?.resetGlobalShortcuts) return;
    setRecordingId(null);
    setSaving(true);
    void bridge
      .resetGlobalShortcuts()
      .then((next) => {
        if (!next.length) {
          toast.error('未能确认快捷键的注册结果');
          return;
        }
        setShortcuts(next);
        if (next.some((item) => !item.registered || item.conflict)) {
          toast.warning('已恢复默认组合，部分快捷键未生效');
        } else {
          toast.success('已恢复全部默认全局快捷键');
        }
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
          embedded ? 'items-center py-[17px]' : 'border-b border-hairline px-6 py-4',
        )}
      >
        <div className="min-w-0 flex-1">
          <h3 className="text-[13.5px] font-semibold leading-[20px] text-ink-primary">
            全局快捷键
          </h3>
          <p className="mt-1 text-[12px] leading-[18px] text-ink-secondary">
            {!bridge?.getGlobalShortcuts
              ? '这里展示默认按键组合，请在桌面客户端中修改。'
              : shortcuts === 'loading'
                ? '正在读取全局快捷键…'
                : shortcuts === 'error'
                  ? '无法读取全局快捷键，暂时展示默认按键组合。请重新打开此页。'
                  : canRecord
                    ? '在其他应用中同样生效。点击键帽录入，按 Esc 取消。'
                    : '当前仅可查看全局快捷键。'}
          </p>
        </div>
        <Button
          variant="secondary"
          size="xs"
          data-testid="reset-global-shortcuts-btn"
          disabled={saving || !canReset}
          onClick={handleReset}
        >
          <RotateCcw className="h-3 w-3" />
          <span>恢复默认</span>
        </Button>
      </div>

      <div className={cn('divide-y divide-hairline', embedded ? 'border-t border-hairline' : '')}>
        {items.map((item) => {
          const isRecording = recordingId === item.id;
          return (
            <div
              key={item.id}
              data-testid={`global-shortcut-row-${item.id}`}
              className={cn(
                'flex flex-wrap items-center justify-between gap-3 py-3 transition-colors',
                embedded ? 'min-h-[67px]' : 'px-6',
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

              <div className="flex shrink-0 flex-row-reverse items-center gap-3">
                <button
                  type="button"
                  data-testid={`record-shortcut-${item.id}`}
                  aria-label={`修改快捷键，${item.label}，${item.accelerator}`}
                  disabled={saving || !canRecord}
                  onClick={() => setRecordingId(isRecording ? null : item.id)}
                  className={cn(
                    'inline-flex h-[34px] min-w-[140px] items-center justify-center rounded-lg border px-3 text-[13px] font-medium leading-none transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/30',
                    isRecording
                      ? 'border-brand bg-brand-soft text-brand'
                      : item.conflict
                        ? 'border-border-danger-soft bg-surface text-status-danger hover:border-status-danger'
                        : 'border-border-soft bg-subtle text-ink-primary hover:border-brand/40',
                  )}
                >
                  {isRecording
                    ? '请按下组合键…'
                    : item.accelerator.replace(/\+/g, ' + ')}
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
                ) : item.registered ? (
                  <span className="inline-flex min-w-[66px] items-center justify-center gap-1.5 rounded-[5px] bg-success-soft px-2 py-[3px] text-[11px] font-medium leading-[14px] text-status-success">
                    <span
                      className="h-[6px] w-[6px] shrink-0 rounded-full bg-status-success"
                      aria-hidden="true"
                    />
                    <span>已生效</span>
                  </span>
                ) : (
                  <span className="min-w-[66px] text-center text-[11px] text-ink-muted">
                    {loaded ? '未生效' : '默认组合'}
                  </span>
                )}
              </div>
            </div>
          );
        })}
      </div>
      <Dialog open={Boolean(recording)} onOpenChange={(open) => { if (!open) setRecordingId(null); }}>
        <DialogContent className="max-h-[88vh] max-w-[488px] overflow-y-auto rounded-2xl p-6">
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
    return <div id="settings-shortcuts" tabIndex={-1} data-testid="global-shortcuts-card">{innerContent}</div>;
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
