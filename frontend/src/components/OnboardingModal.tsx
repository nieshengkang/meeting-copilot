import { useState } from 'react';
import {
  ArrowRight,
  BookOpen,
  FlaskConical,
  KeyRound,
  Mic,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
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
    icon: KeyRound,
    title: '选择模型或先试演示',
    desc: '接入阿里云百炼 / DeepSeek 等云端模型，或直接用本机演示模式熟悉流程',
  },
  {
    step: '02',
    icon: BookOpen,
    title: '导入业务资料与术语',
    desc: '支持 Word、PDF、Excel、CSV、Markdown 等需求资料与术语词典，让会议解释紧贴你的项目背景',
  },
  {
    step: '03',
    icon: Mic,
    title: '实时转写与语境解释',
    desc: '开会时自动梳理要点、业务逻辑与建议提问，随时一键追问',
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
            <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-callout text-brand dark:text-brand-hover">
              <Sparkles className="h-5 w-5" />
            </div>
            <div>
              <DialogTitle className="text-[18px] font-semibold">
                欢迎使用 Meeting Copilot
              </DialogTitle>
              <DialogDescription className="mt-0.5 text-xs">
                {isProduction
                  ? '检测到当前尚未配置真实模型服务，请先配置云端或本机模型密钥后再开启实时会议。'
                  : '检测到当前尚未配置云端模型服务，您可以立即配置或先通过演示模式快速体验。'}
              </DialogDescription>
            </div>
          </div>
        </DialogHeader>

        {/* 3-step quick-start overview */}
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
          {STEPS.map((item) => {
            const Icon = item.icon;
            return (
              <div
                key={item.step}
                className="rounded-xl border border-hairline bg-canvas/85 p-3.5"
              >
                <div className="flex items-center justify-between">
                  <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-callout text-brand dark:text-brand-hover">
                    <Icon className="h-3.5 w-3.5" />
                  </span>
                  <span className="tabular-nums-strict text-[11px] font-semibold text-ink-muted">
                    {item.step}
                  </span>
                </div>
                  <div className="mt-2.5 text-xs font-semibold text-ink-primary">
                    {isProduction && item.step === '01' ? '配置真实云端或本地模型' : item.title}
                  </div>
                  <p className="mt-1 text-[11px] leading-4 text-ink-secondary">
                    {isProduction && item.step === '01'
                      ? '接入阿里云百炼 / DeepSeek / Ollama 等真实服务，启用双声道语音转写与解释'
                      : item.desc}
                  </p>
              </div>
            );
          })}
        </div>

        {/* Two clear entry choices */}
        <div className="space-y-2.5">
          <Button
            data-testid="onboarding-configure-btn"
            variant="primary"
            size="lg"
            className="w-full justify-between px-4"
            onClick={() => onConfigureModels(dontShowAgain)}
          >
            <span className="flex items-center gap-2">
              <KeyRound className="h-4 w-4" />
              <span>立即配置云端模型（如阿里云百炼）</span>
            </span>
            <ArrowRight className="h-4 w-4" />
          </Button>

          {!isProduction ? (
            <Button
              data-testid="onboarding-demo-btn"
              variant="secondary"
              size="lg"
              className="w-full justify-between px-4"
              onClick={() => onUseDemoMode(dontShowAgain)}
            >
              <span className="flex items-center gap-2">
                <FlaskConical className="h-4 w-4 text-status-warning" />
                <span>先用演示模式体验</span>
              </span>
              <span className="text-xs font-normal text-ink-muted">
                暂不填写密钥
              </span>
            </Button>
          ) : (
            <Button
              data-testid="onboarding-later-btn"
              variant="secondary"
              size="lg"
              className="w-full justify-center px-4"
              onClick={() => onDismiss(dontShowAgain)}
            >
              <span>稍后自行前往设置页配置</span>
            </Button>
          )}
        </div>

        {/* Footer: Privacy reassurance + Don't show again checkbox */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-hairline pt-3.5 text-xs text-ink-secondary">
          <span className="inline-flex items-center gap-1.5 text-[11px] text-ink-muted">
            <ShieldCheck className="h-3.5 w-3.5 text-status-success" />
            <span>密钥由本机系统加密保护，不上传、不明文保存</span>
          </span>

          <label className="inline-flex cursor-pointer items-center gap-2 select-none text-xs text-ink-secondary">
            <input
              type="checkbox"
              data-testid="onboarding-dont-show-checkbox"
              checked={dontShowAgain}
              onChange={(e) => setDontShowAgain(e.target.checked)}
              className="h-3.5 w-3.5 rounded border-border-soft accent-brand"
            />
            <span>下次不再提示</span>
          </label>
        </div>
      </DialogContent>
    </Dialog>
  );
}
