import { useState } from 'react';
import { ArrowRight, CircleCheck, FlaskConical, FolderOpen, Headphones, KeyRound } from 'lucide-react';
import { LingPortrait } from './Ling';
import { Button } from './ui';
import './Welcome.css';

export interface FirstLaunchWelcomeProps {
  isProduction?: boolean;
  modelsReady?: boolean;
  kbDocCount?: number;
  audioReady?: boolean;
  audioDeviceHint?: string;
  manualPreview?: boolean;
  onConfigureModels: (dontShowAgain: boolean) => void;
  onImportDocs: (dontShowAgain: boolean) => void;
  onCheckAudio: (dontShowAgain: boolean) => void;
  onUseDemoMode: (dontShowAgain: boolean) => void;
  onDismiss: (dontShowAgain: boolean) => void;
}

export function FirstLaunchWelcome({
  isProduction = false,
  modelsReady = false,
  kbDocCount = 0,
  audioReady = false,
  audioDeviceHint,
  manualPreview = false,
  onConfigureModels,
  onImportDocs,
  onCheckAudio,
  onUseDemoMode,
  onDismiss,
}: FirstLaunchWelcomeProps) {
  const [dontShowAgain, setDontShowAgain] = useState(true);
  const docsReady = kbDocCount > 0;

  const steps = [
    {
      icon: KeyRound, title: '配置模型', ready: modelsReady,
      status: modelsReady ? '已配置模型' : '语音与解释',
      detail: '可选豆包 Seed-ASR 2.0 与通义千问，支持 100 词动态热词。',
      id: 'first-launch-step1-btn', select: onConfigureModels,
    },
    {
      icon: FolderOpen, title: '导入项目文档', ready: docsReady,
      status: docsReady ? `已导入 ${kbDocCount} 篇文档` : '可选',
      detail: '支持 Word、Excel、PDF 等 7 种格式。会中可点开引用核对原文。',
      id: 'first-launch-import-kb-btn', select: onImportDocs,
    },
    {
      icon: Headphones, title: '检查系统回采', ready: audioReady,
      status: audioReady ? '已识别设备' : '会前检查',
      detail: audioDeviceHint ? `当前输出设备为 ${audioDeviceHint}。请确认与会议软件一致。`
        : '核对扬声器与麦克风。系统声音和我的发言分开转写。',
      id: 'first-launch-audio-btn', select: onCheckAudio,
    },
  ];

  return (
    <section data-testid="onboarding-modal" aria-label="欢迎使用 Meeting Copilot 首次引导"
      className="ling-welcome">
      <div data-testid="first-launch-welcome" className="ling-welcome-layout mc-card-enter">
        <section className="ling-welcome-hero">
          <LingPortrait pose="hello" />
          <div className="relative">
            <p className="text-sm font-medium text-ink-secondary">欢迎使用 Meeting Copilot</p>
            <h2>你好，我是<span className="text-brand">小聆</span></h2>
            <p className="leading-7 text-ink-secondary">我会帮你记录发言、解释需求，核对文档里的原话。<br />会议结束后，还能整理纪要和行动项。</p>
            <div className="mt-6 flex flex-wrap items-center gap-3">
              <Button data-testid="onboarding-configure-btn" variant="primary" size="lg"
                onClick={() => onConfigureModels(dontShowAgain)}>
                {modelsReady ? '前往系统设置' : '前往配置云端 / 本地模型'} <ArrowRight size={16} />
              </Button>
              {manualPreview || isProduction ? (
                <Button data-testid="onboarding-later-btn" size="lg"
                  onClick={() => onDismiss(manualPreview ? false : dontShowAgain)}>
                  {manualPreview ? '返回工作台' : '跳过，直接进入工作台'}
                </Button>
              ) : (
                <Button data-testid="onboarding-demo-btn" size="lg" onClick={() => onUseDemoMode(dontShowAgain)}>
                  <FlaskConical size={16} className="text-status-warning" /> 先用演示模式体验
                </Button>
              )}
            </div>
          </div>
        </section>
        <div className="ling-steps">
          {steps.map(({ icon: Icon, ready, title, status, id, select, detail }) => (
            <button type="button" key={id} data-testid={id} onClick={() => select(dontShowAgain)}>
              <span className="flex items-center gap-2">
                <span className="ling-step-icon"><Icon size={21} /></span>
                <strong>{title}</strong>
                <ArrowRight className="ml-auto text-ink-muted" size={16} />
              </span>
              <span className="my-2.5 flex items-center gap-1 text-xs font-medium text-ink-muted">
                {ready && <CircleCheck size={14} className="text-status-success" />}{status}
              </span>
              <span className="block break-words text-[13px] leading-[1.8] text-ink-secondary">{detail}</span>
            </button>
          ))}
        </div>
        <footer className="flex justify-center text-xs text-ink-muted">
          {manualPreview ? '当前为手动重看模式，返回工作台不会影响已有配置与引导状态' : (
            <label className="inline-flex cursor-pointer items-center gap-2">
              <input type="checkbox" data-testid="onboarding-dont-show-checkbox" checked={dontShowAgain}
                onChange={e => setDontShowAgain(e.target.checked)} className="h-4 w-4 accent-brand" />
              完成或跳过后记住选择，可按 F1 重看引导
            </label>
          )}
        </footer>
      </div>
    </section>
  );
}
