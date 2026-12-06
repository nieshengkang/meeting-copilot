import { useState } from 'react';
import {
  ArrowRight,
  FlaskConical,
} from 'lucide-react';
import iconSparkle from '../assets/figma/icon-sparkle.svg';
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from './ui';

export interface OnboardingModalProps {
  open: boolean;
  isProduction?: boolean;
  onConfigureModels: (dontShowAgain: boolean) => void;
  onUseDemoMode: (dontShowAgain: boolean) => void;
  onDismiss: (dontShowAgain: boolean) => void;
}

const STEPS = [
  {
    step: '01',
    title: '接入模型或先试演示',
    desc: '填写豆包/百炼密钥，所有 Key 仅本机系统加密保护，或先用演示模式熟悉流程',
  },
  {
    step: '02',
    title: '导入业务文档与术语',
    desc: '支持 Word / Excel / PDF 等 7 类文档与术语词典，贴合项目背景',
  },
  {
    step: '03',
    title: '开会实时转写与解释',
    desc: '自动提炼大白话要点、历史出处与建议追问，随时一键追问',
  },
] as const;

export function OnboardingModal({
  open,
  isProduction = false,
  onConfigureModels,
  onUseDemoMode,
  onDismiss,
}: OnboardingModalProps) {
  const [dontShowAgain, setDontShowAgain] = useState(true);

  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) {
          onDismiss(dontShowAgain);
        }
      }}
    >
      <DialogContent
        data-testid="onboarding-modal"
        className="max-w-[540px] gap-5 rounded-2xl p-6"
      >
        <DialogHeader>
          <div className="mb-1 flex items-center gap-3">
            <div className="flex h-[38px] w-[38px] shrink-0 items-center justify-center rounded-[10px] bg-brand-soft">
              <img src={iconSparkle} alt="" width={18} height={18} />
            </div>
            <div>
              <DialogTitle className="text-[17px] font-bold leading-[24px]">
                欢迎使用 Meeting Copilot
              </DialogTitle>
              <DialogDescription className="mt-0.5 text-[12.5px]">
                {isProduction
                  ? '检测到当前尚未配置真实模型服务，请先配置云端或本机模型密钥后再开启实时会议。'
                  : '检测到尚未配置真实模型密钥，完成以下 3 步即可开启实时评审副驾驶。'}
              </DialogDescription>
            </div>
          </div>
        </DialogHeader>

        {/* Screen K Panel 1: 3-step quick-start overview cards */}
        <div className="grid grid-cols-1 gap-[12px] sm:grid-cols-3">
          {STEPS.map((item) => (
            <div
              key={item.step}
              className="rounded-[10px] border border-hairline bg-canvas p-[14px]"
            >
              <div className="tabular-nums-strict text-[11px] font-bold tracking-wide text-brand dark:text-brand-hover">
                STEP {item.step}
              </div>
              <div className="mt-1.5 text-[13px] font-bold leading-[18px] text-ink-primary">
                {isProduction && item.step === '01' ? '配置真实云端或本地模型' : item.title}
              </div>
              <p className="mt-1.5 text-[11.5px] leading-[17px] text-ink-secondary">
                {isProduction && item.step === '01'
                  ? '接入豆包 / 阿里云百炼 / Ollama 等真实服务，启用双声道语音转写与解释'
                  : item.desc}
              </p>
            </div>
          ))}
        </div>

        {/* Screen K Panel 1: Clean single-row footer with checkbox left & primary actions right */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-hairline pt-[16px]">
          <label className="inline-flex cursor-pointer items-center gap-2 select-none text-[12px] text-ink-secondary">
            <input
              type="checkbox"
              data-testid="onboarding-dont-show-checkbox"
              checked={dontShowAgain}
              onChange={(e) => setDontShowAgain(e.target.checked)}
              className="h-3.5 w-3.5 rounded border-border-soft accent-brand"
            />
            <span>配置完成后不再自动弹出</span>
          </label>

          <div className="flex flex-wrap items-center gap-[8px]">
            {!isProduction ? (
              <Button
                data-testid="onboarding-demo-btn"
                variant="secondary"
                size="sm"
                onClick={() => onUseDemoMode(dontShowAgain)}
              >
                <FlaskConical className="h-3.5 w-3.5 text-status-warning" />
                <span>先用演示模式体验</span>
              </Button>
            ) : (
              <Button
                data-testid="onboarding-later-btn"
                variant="secondary"
                size="sm"
                onClick={() => onDismiss(dontShowAgain)}
              >
                <span>稍后配置</span>
              </Button>
            )}

            <Button
              data-testid="onboarding-configure-btn"
              variant="primary"
              size="sm"
              onClick={() => onConfigureModels(dontShowAgain)}
            >
              <span>立即配置云端模型（如阿里云百炼）</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
