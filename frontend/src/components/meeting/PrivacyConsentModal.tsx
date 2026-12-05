import { ShieldCheck, X } from 'lucide-react';
import iconShield from '../../assets/figma/icon-shield.svg';
import { Button } from '../ui';

export interface PrivacyConsentModalProps {
  open: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

export function PrivacyConsentModal({
  open,
  onConfirm,
  onCancel,
}: PrivacyConsentModalProps) {
  if (!open) {
    return null;
  }

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/40 p-4 backdrop-blur-[2px] dark:bg-black/60"
      role="dialog"
      aria-modal="true"
      aria-labelledby="privacy-consent-title"
      data-testid="privacy-consent-modal"
    >
      <div className="w-full max-w-lg rounded-2xl border border-hairline bg-surface text-ink-primary shadow-modal">
        <div className="flex items-center justify-between border-b border-hairline px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-[38px] w-[38px] shrink-0 items-center justify-center rounded-[10px] bg-brand-soft">
              <img src={iconShield} alt="" width={18} height={18} />
            </div>
            <div>
              <h2
                id="privacy-consent-title"
                className="text-base font-semibold text-ink-primary"
              >
                首次监听隐私与合规提示
              </h2>
              <p className="mt-0.5 text-xs text-ink-secondary">
                开始实时音频监听前，请确认以下隐私保护与会议合规约定
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onCancel}
            className="rounded-lg p-1.5 text-ink-muted transition-colors hover:bg-subtle hover:text-ink-primary"
            aria-label="关闭弹窗"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="space-y-3 px-5 py-4 text-sm text-ink-secondary">
          <div className="rounded-xl border border-status-success/25 bg-status-success/10 p-3.5 text-xs leading-relaxed text-ink-primary">
            <div className="flex items-center gap-1.5 font-semibold text-emerald-700 dark:text-emerald-300">
              <ShieldCheck className="h-4 w-4 shrink-0 text-status-success" />
              <span>本机优先与零原始音频留存</span>
            </div>
            <ul className="mt-2 list-disc space-y-1.5 pl-4 text-ink-secondary">
              <li>
                <strong className="text-ink-primary">仅本机处理</strong>
                ：音频采集、转写记录与知识库数据均运行并保存在您的本机，不做云端账号同步或多人共享。
              </li>
              <li>
                <strong className="text-ink-primary">默认不保存原始音频</strong>
                ：实时监听流仅在内存中重采样并转写为文字，绝不默认向硬盘落盘保存原始会议录音文件。
              </li>
              <li>
                <strong className="text-ink-primary">密钥与外发透明</strong>
                ：如您配置了云端语音识别与大模型，仅会向对应服务商发送实时识别与解释所需片段；演示模式下全程本地模拟。
              </li>
            </ul>
          </div>

          <p className="text-xs leading-relaxed text-ink-secondary">
            请在启用会议监听前确保符合您所在团队与公司的会议录制/转写合规要求，并在必要时告知参会成员。
          </p>
        </div>

        <div className="flex items-center justify-end gap-2.5 rounded-b-2xl border-t border-hairline bg-subtle/50 px-5 py-3.5">
          <Button variant="secondary" size="sm" onClick={onCancel}>
            取消
          </Button>
          <Button
            variant="primary"
            size="sm"
            data-testid="confirm-privacy-consent"
            onClick={onConfirm}
          >
            我已知晓，开始监听
          </Button>
        </div>
      </div>
    </div>
  );
}
