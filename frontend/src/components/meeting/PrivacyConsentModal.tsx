import { ShieldAlert, ShieldCheck, X } from 'lucide-react';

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
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-labelledby="privacy-consent-title"
      data-testid="privacy-consent-modal"
    >
      <div className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
              <ShieldAlert className="h-5 w-5" />
            </div>
            <div>
              <h2
                id="privacy-consent-title"
                className="text-base font-bold text-slate-900"
              >
                首次监听隐私与合规提示
              </h2>
              <p className="text-xs text-slate-500">
                开始实时音频监听前，请确认以下隐私保护与会议合规约定
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onCancel}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
            aria-label="关闭弹窗"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="space-y-3 px-5 py-4 text-sm text-slate-700">
          <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 p-3.5 text-xs leading-relaxed text-emerald-950">
            <div className="flex items-center gap-1.5 font-semibold text-emerald-900">
              <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-600" />
              <span>本机优先与零原始音频留存</span>
            </div>
            <ul className="mt-2 list-disc space-y-1.5 pl-4">
              <li>
                <strong>仅本机处理</strong>：音频采集、转写记录与知识库数据均运行并保存在您的本机（仅
                127.0.0.1 通信），不做云端账号同步或多人共享。
              </li>
              <li>
                <strong>默认不保存原始音频</strong>：实时监听流仅在内存中重采样并转写为文字，绝不默认向硬盘落盘保存原始会议录音文件。
              </li>
              <li>
                <strong>密钥与外发透明</strong>：如您配置了腾讯云 ASR / 云端大模型，仅会向对应服务商发送实时识别与解释所需片段；Mock 模式下全程本地模拟。
              </li>
            </ul>
          </div>

          <p className="text-xs leading-relaxed text-slate-600">
            请在启用会议监听前确保符合您所在团队与公司的会议录制/转写合规要求，并在必要时告知参会成员。
          </p>
        </div>

        <div className="flex items-center justify-end gap-2.5 border-t border-slate-200 bg-slate-50 px-5 py-3.5 rounded-b-2xl">
          <button
            type="button"
            onClick={onCancel}
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            取消
          </button>
          <button
            type="button"
            data-testid="confirm-privacy-consent"
            onClick={onConfirm}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700"
          >
            我已知晓，开始监听
          </button>
        </div>
      </div>
    </div>
  );
}
