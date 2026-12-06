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

        <div className="space-y-3 px-[24px] py-[18px] text-sm text-ink-secondary">
          <div className="rounded-[10px] bg-success-soft px-[16px] py-[14px] text-[12.5px] leading-[20px] text-ink-primary">
            <div className="flex items-center gap-1.5 font-bold text-[#059669] dark:text-[#34D399]">
              <ShieldCheck className="h-4 w-4 shrink-0 text-status-success" />
              <span>本机优先与零原始音频留存承诺</span>
            </div>
            <ul className="mt-2 space-y-1.5 text-[12px] leading-[19px] text-ink-secondary">
              <li>
                · <strong className="text-ink-primary">仅本机处理</strong>
                ：转写记录、声纹特征与知识库均保存在您的本机，不做云端同步或多人共享。
              </li>
              <li>
                · <strong className="text-ink-primary">默认不保存原始音频</strong>
                ：监听流仅在内存中重采样并实时转写，绝不默认向硬盘保存录音文件。
              </li>
              <li>
                · <strong className="text-ink-primary">外发透明可控</strong>
                ：仅向您主动配置的云端识别与大模型发送识别片段，热词严禁外发文档正文。
              </li>
            </ul>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 rounded-b-2xl border-t border-hairline px-[24px] py-[14px]">
          <span className="text-[11.5px] text-ink-muted">
            请确保符合您所在团队的会议录制/转写合规要求
          </span>
          <div className="flex items-center gap-2">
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
    </div>
  );
}
