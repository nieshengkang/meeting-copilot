import { useState } from 'react';
import { ArrowRight, ChevronRight, CircleCheck, FlaskConical, FolderOpen, Headphones, KeyRound } from 'lucide-react';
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
  revisiting?: boolean;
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
  revisiting = false,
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
      icon: KeyRound, title: '配置模型', caption: '配置语音与解释服务', ready: modelsReady,
      status: modelsReady ? '已配置模型选项' : '语音与解释',
      detail: modelsReady ? '请在设置中核对语音和解释服务的密钥，并测试连接。'
        : '可选豆包 Seed-ASR 2.0 与通义千问，密钥在本机加密保存。',
      id: 'first-launch-step1-btn', select: onConfigureModels,
    },
    {
      icon: FolderOpen, title: '导入项目文档', caption: '核对需求原文与会中改动', ready: docsReady,
      status: docsReady ? `已导入 ${kbDocCount} 篇文档` : '可选',
      detail: '支持 Word、Excel、PDF 等 7 种格式。会中可点开引用核对原文。',
      id: 'first-launch-import-kb-btn', select: onImportDocs,
    },
    {
      icon: Headphones, title: '检查系统回采', caption: '确认能听到对方的声音', ready: audioReady,
      status: audioReady ? '已识别设备' : '会前检查',
      detail: audioDeviceHint ? `已检测到输出设备  ${audioDeviceHint}。请确认与会议软件一致。`
        : '系统声记录他人，麦克风记录自己。可单独关闭麦克风。',
      id: 'first-launch-audio-btn', select: onCheckAudio,
    },
  ];

  return (
    <section data-testid="onboarding-modal" aria-label="欢迎使用 Meeting Copilot"
      className="ling-welcome">
      <div data-testid="first-launch-welcome" className="ling-welcome-layout mc-card-enter">
        <section className="ling-welcome-hero">
          <LingPortrait pose="hello" />
          <div className="relative">
            <h2>你好，我是<span className="text-brand">小聆</span></h2>
            <h3>你的会议需求评审助手</h3>
            <p>开会时，我把讨论实时转成文字，用大白话解释需求。<br />会后，你可以回看原话，核对结论和待办。</p>
            <div className="mt-9 flex flex-wrap items-center gap-2">
              {manualPreview || isProduction ? (
                <Button data-testid="onboarding-later-btn" variant="primary" size="lg"
                  onClick={() => onDismiss(manualPreview ? false : dontShowAgain)}>
                  {manualPreview ? '返回工作台' : '进入工作台'} <ArrowRight size={19} />
                </Button>
              ) : (
                <Button data-testid="onboarding-demo-btn" variant="primary" size="lg" onClick={() => onUseDemoMode(dontShowAgain)}>
                  <FlaskConical size={16} /> 进入演示工作台
                </Button>
              )}
              <Button data-testid="onboarding-configure-btn" variant="ghost" size="lg"
                onClick={() => onConfigureModels(dontShowAgain)}>配置模型</Button>
            </div>
          </div>
        </section>
        <div className="ling-steps">
          {steps.map(({ icon: Icon, ready, title, status, id, select, detail, caption }) => (
            <button type="button" key={id} data-testid={id} onClick={() => select(dontShowAgain)}
              aria-description={detail} title={status + ' · ' + detail}>
              <span className="ling-step-icon"><Icon size={23} /></span>
              <span>
                <strong>{title}</strong>
                <small>{ready ? <><CircleCheck size={14} className="text-status-success" />{status}</> : caption}</small>
              </span>
              <ChevronRight className="ml-auto text-ink-muted" size={17} />
            </button>
          ))}
        </div>
      </div>
        <footer className="flex justify-center text-xs text-ink-muted">
          {manualPreview ? (
            revisiting ? '当前为手动重看模式，返回工作台后保留原有偏好。' : '按 F1 打开帮助中心，随时重看产品导览。'
          ) : (
            <label className="inline-flex cursor-pointer items-center gap-2">
              <input type="checkbox" data-testid="onboarding-dont-show-checkbox" checked={dontShowAgain}
                onChange={e => setDontShowAgain(e.target.checked)} className="h-4 w-4 accent-brand" />
              {isProduction ? '完成或跳过后记住选择，可按 F1 重看引导' : '记住选择 · 按 F1 可重看引导'}
            </label>
          )}
        </footer>
    </section>
  );
}
