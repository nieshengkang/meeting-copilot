import { useState } from 'react';
import { ArrowRight, ArrowUpRight, AudioLines, Check, FlaskConical, Headphones, LibraryBig } from 'lucide-react';
import { VoiceWave } from './VoiceWave';
import brandEmblem from '../assets/xiaoqi/brand-emblem.png';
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

  const links = [
    { icon: AudioLines, tone: 'bg-brand-soft text-brand-bright', ready: modelsReady, action: onConfigureModels,
      id: 'first-launch-step1-btn', label: '接入语音识别与大模型',
      hint: modelsReady ? '已配置模型，可在设置中调整模型与密钥。' : '推荐豆包 Seed-ASR 与通义千问，密钥在本机加密保存。' },
    { icon: LibraryBig, tone: 'bg-violet-soft text-violet-700 dark:text-violet-300', ready: docsReady, action: onImportDocs,
      id: 'first-launch-import-kb-btn', label: '导入项目文档与术语表',
      hint: docsReady ? `已导入 ${kbDocCount} 篇文档，可在会议中查阅原文。` : '支持 Word、Excel、PDF 等 7 类文档，开会时随手查原文。' },
    { icon: Headphones, tone: 'bg-success-soft text-status-success', ready: audioReady, action: onCheckAudio,
      id: 'first-launch-audio-btn', label: '检查声音来源',
      hint: audioReady && audioDeviceHint ? `已识别本机音频（${audioDeviceHint}）` : '系统声记录他人，麦克风记录自己。可单独关闭麦克风。' },
  ];
  return (
    <section data-testid="onboarding-modal" className="relative flex min-h-full flex-col overflow-auto bg-surface">
      <div data-testid="first-launch-welcome" className="relative isolate my-auto shrink-0 overflow-hidden px-[7%] py-10">
        <VoiceWave interactive className="-right-[12%] top-[6%] -z-10 h-[64%] w-[70%] -rotate-6 opacity-75 dark:opacity-95" />
        <div className="flex items-center gap-3 text-[21px] font-bold tracking-tight">
          <img src={brandEmblem} alt="" width="36" height="36"/><span><span className="sr-only">欢迎使用 </span>Meeting Copilot</span>
        </div>
        <h1 className="mb-5 mt-8 text-[clamp(34px,3.6vw,60px)] font-bold leading-[1.24] tracking-tight">
          听懂这次讨论，<br/>查清上次怎么定的。
        </h1>
        <p className="text-[clamp(14px,1.2vw,17px)] leading-loose text-ink-secondary">
          开会时同步看转写和解释，随时翻回需求原文。<br/>散会后，把结论和待确认的问题整理成纪要。
        </p>
        <div className="mt-7 flex flex-wrap items-center gap-3">
        <button
          type="button"
          data-testid="onboarding-configure-btn"
          onClick={() => onConfigureModels(dontShowAgain)}
          className="mc-press inline-flex h-11 items-center gap-3 rounded-[10px] bg-brand px-5 text-sm font-semibold text-white hover:brightness-95"
        >
          <span>{modelsReady ? '前往系统设置' : '前往配置云端 / 本地模型'}</span>
          <ArrowRight className="h-[16px] w-[16px]" aria-hidden="true" />
        </button>

        {manualPreview ? (
          <button
            type="button"
            data-testid="onboarding-later-btn"
            onClick={() => onDismiss(false)}
            className="inline-flex h-11 items-center gap-2 rounded-[10px] px-4 text-sm font-medium text-ink-secondary hover:bg-subtle"
          >
            返回工作台
          </button>
        ) : !isProduction ? (
          <button
            type="button"
            data-testid="onboarding-demo-btn"
            onClick={() => onUseDemoMode(dontShowAgain)}
            className="inline-flex h-11 items-center gap-2 rounded-[10px] px-4 text-sm font-medium text-ink-secondary hover:bg-subtle"
          >
            <FlaskConical className="h-4 w-4 text-status-warning" aria-hidden="true" />
            <span>先用演示模式体验</span>
          </button>
        ) : (
          <button
            type="button"
            data-testid="onboarding-later-btn"
            onClick={() => onDismiss(dontShowAgain)}
            className="inline-flex h-11 items-center gap-2 rounded-[10px] px-4 text-sm font-medium text-ink-secondary hover:bg-subtle"
          >
            跳过，直接进入工作台
          </button>
        )}
      </div>
        <div className="mt-[clamp(40px,7vh,96px)] grid grid-cols-3 border-t pt-7">
          {links.map(({ id, tone, action, label, hint, ready, icon: Icon }) => (
            <button type="button" key={id} data-testid={id} onClick={() => action(dontShowAgain)}
              className="mc-action group flex min-w-0 flex-col border-l px-[9%] text-left first:border-0 first:pl-0 last:pr-0">
              <span className="flex w-full items-center justify-between">
                <span className={`mc-action-icon grid h-11 w-11 place-items-center rounded-xl ${tone}`}><Icon size={22}/></span>
                {ready ? <Check size={19} className="text-status-success"/> : <ArrowUpRight size={19} className="text-ink-muted group-hover:text-brand-bright"/>}
              </span>
              <strong className="mb-2 mt-4 text-base group-hover:text-brand-bright">{label}</strong>
              <span className="line-clamp-2 break-all text-sm leading-6 text-ink-muted" title={hint}>{hint}</span>
            </button>
          ))}
        </div>
        {revisiting && <p className="mt-7 text-xs text-ink-muted">当前为手动重看模式，返回工作台后保留原有偏好。</p>}
        {!manualPreview && <label className="mt-7 flex w-fit items-center gap-2 text-xs text-ink-muted">
          <input type="checkbox" data-testid="onboarding-dont-show-checkbox" className="h-4 w-4 accent-brand"
            checked={dontShowAgain} onChange={e => setDontShowAgain(e.target.checked)} />记住已完成首次引导
        </label>}
      </div>
    </section>
  );
}
