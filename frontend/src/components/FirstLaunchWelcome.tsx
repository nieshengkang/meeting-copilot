import { useState } from 'react';
import { Check, FlaskConical } from 'lucide-react';
import iconBrandWave from '../assets/figma/icon-brand-wave.svg';
import iconShield from '../assets/figma/icon-shield.svg';
import { cn } from './ui';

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

/**
 * Wave 15 (Figma Screen O1 Light / O2 Dark):
 * Full-workspace immersive first-launch welcome landing that replaces the legacy
 * empty-workbench flicker + stacked double-modal sequence (OD-026, Decision 18 §2.3).
 *
 * Preserves legacy `onboarding-*` data-testid hooks so existing test suites stay green.
 */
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

  const stepCards = [
    {
      num: 'STEP 01',
      badge: modelsReady ? '已配置模型' : '主力推荐 · 待配置',
      badgeClass: modelsReady
        ? 'bg-success-soft text-status-success'
        : 'bg-brand-soft text-brand dark:text-brand-hover',
      checked: modelsReady,
      highlight: !modelsReady,
      title: '接入语音识别与大模型密钥',
      desc: isProduction
        ? '主力推荐火山引擎豆包 Seed-ASR（双向流式二遍精修 + 100 词动态热词），同时兼容阿里云百炼千问与本机 Ollama。'
        : '主力推荐火山引擎豆包 Seed-ASR（双向流式二遍精修 + 100 词动态热词），也支持先用演示模式熟悉完整流程。',
      detail: '所有 API Key 仅由 Windows DPAPI 本机加密存储，绝不上传第三方服务器。',
      cta: modelsReady ? '调整模型与密钥' : '立即配置模型',
      ctaTestId: 'first-launch-step1-btn',
      primary: !modelsReady,
      onClick: () => onConfigureModels(dontShowAgain),
    },
    {
      num: 'STEP 02',
      badge: docsReady ? `已导入 ${kbDocCount} 篇文档` : '可选 · 会前加分项',
      badgeClass: docsReady
        ? 'bg-success-soft text-status-success'
        : 'bg-subtle text-ink-secondary',
      checked: docsReady,
      highlight: false,
      title: '导入首批项目文档与术语表',
      desc: '支持 Word / Excel / PDF / Markdown / CSV 等 7 类文档与超大表格整行表头复写切块，自动沉淀项目专属术语热词。',
      detail: '反幻觉铁律：历史需求关系仅依据您的本地知识库片段并附可点击出处。',
      cta: docsReady ? '管理项目知识库' : '导入首批文档',
      ctaTestId: 'first-launch-import-kb-btn',
      primary: false,
      onClick: () => onImportDocs(dontShowAgain),
    },
    {
      num: 'STEP 03',
      badge: audioReady ? '本机已自动检测就绪' : '开会前可快速检查',
      badgeClass: audioReady
        ? 'bg-success-soft text-status-success'
        : 'bg-subtle text-ink-secondary',
      checked: audioReady,
      highlight: false,
      title: '声卡回环与防共享隐身悬浮窗',
      desc: audioDeviceHint
        ? `已识别本机音频设备（${audioDeviceHint}）；会中可一键唤起系统级防共享隐身悬浮窗，并支持 Alt+Shift+* 全局盲操。`
        : 'Windows 原生分离「他人」与「我」双路音频，默认开启防共享隐身悬浮窗，并支持 Alt+Shift+* 全局盲操。',
      detail: '默认不留存原始音频文件，本地 CAM++ 声纹引擎仅在 45s 内存环运行。',
      cta: '查看声卡与快捷键',
      ctaTestId: 'first-launch-audio-btn',
      primary: false,
      onClick: () => onCheckAudio(dontShowAgain),
    },
  ] as const;

  return (
    <section
      data-testid="onboarding-modal"
      aria-label="欢迎使用 Meeting Copilot 首次引导"
      className="flex min-h-full w-full flex-1 flex-col items-center justify-center bg-canvas px-6 pb-[36px] pt-[40px] lg:px-[48px]"
    >
      <div
        data-testid="first-launch-welcome"
        className="mx-auto flex w-full max-w-[940px] flex-col items-center gap-[26px] mc-card-enter"
      >
        {/* Hero Header (Figma Screen O1 HeroTop) */}
        <header className="flex flex-col items-center gap-[12px] text-center">
          <div
            aria-hidden="true"
            className="flex h-[56px] w-[56px] items-center justify-center rounded-[15px] shadow-[0_8px_16px_rgba(51,112,255,0.28)]"
            style={{
              backgroundImage:
                'linear-gradient(127deg, rgb(76, 130, 255) 0%, rgb(51, 112, 255) 39.3%, rgb(36, 91, 219) 71.4%)',
            }}
          >
            <img src={iconBrandWave} alt="" width={30} height={30} />
          </div>

          <span className="inline-flex items-center rounded-full bg-brand-soft px-[12px] py-[4px] text-[11.5px] font-medium leading-[17px] text-brand dark:text-brand-hover">
            首次使用引导 · 3 分钟完成会前就绪
          </span>

          <h1 className="text-[24px] font-bold leading-[38px] tracking-tight text-ink-primary sm:text-[26px]">
            欢迎使用 Meeting Copilot，您的本地需求评审副驾驶
          </h1>

          <p className="max-w-[680px] text-[13.5px] font-normal leading-[20px] text-ink-secondary">
            无需邀请机器人入会，通过 Windows 原生声卡实时分离「他人」与「我」双路音频，结合本机知识库给出带可点击出处的人话解释与建议追问。
          </p>
        </header>

        {/* 3-Step Interactive Readiness Cards (Figma Screen O1 SetupStepCards: 336px balanced height, 18px gap) */}
        <div className="grid w-full grid-cols-1 gap-[18px] lg:grid-cols-3">
          {stepCards.map((card) => (
            <div
              key={card.num}
              className={cn(
                'flex min-h-[336px] flex-col justify-between gap-4 rounded-[16px] border bg-surface px-[22px] pb-[20px] pt-[22px] shadow-soft transition-colors',
                card.highlight
                  ? 'border-[1.5px] border-brand dark:border-brand-hover'
                  : 'border-hairline',
              )}
            >
              <div className="flex flex-col gap-[10px]">
                <div className="flex items-center justify-between gap-2">
                  <span className="tabular-nums-strict text-[11px] font-bold leading-[16px] tracking-wide text-brand dark:text-brand-hover">
                    {card.num}
                  </span>
                  <span
                    className={cn(
                      'inline-flex items-center gap-1 rounded-full px-[8px] py-[3px] text-[10.5px] font-medium leading-[16px]',
                      card.badgeClass,
                    )}
                  >
                    {card.checked ? (
                      <Check className="h-3 w-3 shrink-0" aria-hidden="true" />
                    ) : null}
                    <span>{card.badge}</span>
                  </span>
                </div>

                <h2 className="text-[15.5px] font-bold leading-[23px] text-ink-primary">
                  {card.title}
                </h2>

                <p className="text-[12.5px] font-normal leading-[19px] text-ink-secondary">
                  {card.desc}
                </p>

                <div
                  className={cn(
                    'rounded-[8px] px-[10px] py-[8px] text-[11px] font-normal leading-[16px] text-ink-secondary',
                    card.highlight ? 'bg-callout' : 'bg-canvas',
                  )}
                >
                  {card.detail}
                </div>
              </div>

              <button
                type="button"
                data-testid={card.ctaTestId}
                onClick={card.onClick}
                className={cn(
                  'inline-flex w-full items-center justify-center gap-1.5 rounded-[9px] px-[14px] py-[9px] text-[12.5px] font-medium leading-[19px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40',
                  card.primary
                    ? 'bg-brand text-white hover:bg-brand-hover'
                    : 'border border-border-soft bg-canvas text-ink-primary hover:bg-subtle dark:bg-subtle dark:hover:bg-subtle/80',
                )}
              >
                <span>{card.primary ? `${card.cta} →` : card.cta}</span>
              </button>
            </div>
          ))}
        </div>

        {/* Workflow Journey Ribbon (Figma Screen O1 WorkflowRibbon) */}
        <div className="flex w-full flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-[12px] border border-border-soft bg-callout px-[20px] py-[12px] text-[12px] leading-[18px]">
          <span className="font-bold text-brand dark:text-brand-hover">典型使用闭环：</span>
          <span className="font-medium text-ink-primary">① 会前导入 PRD / 表格</span>
          <span className="text-ink-muted" aria-hidden="true">
            →
          </span>
          <span className="font-medium text-ink-primary">② 会中防共享隐身悬浮看人话解释</span>
          <span className="text-ink-muted" aria-hidden="true">
            →
          </span>
          <span className="font-medium text-ink-primary">③ 结束会议后台自动生成结构化纪要</span>
        </div>

        {/* Bottom Trust & User-Freedom Action Bar (Figma Screen O1 WelcomeFooterActions) */}
        <footer className="flex w-full flex-wrap items-center justify-between gap-4 border-t border-hairline pt-[14px]">
          {manualPreview ? (
            <div className="inline-flex items-center gap-[8px] text-[12px] leading-[18px] text-ink-secondary">
              <img src={iconShield} alt="" width={14} height={14} className="shrink-0" />
              <span>当前为手动重看模式，返回工作台不会影响已有配置与引导状态</span>
            </div>
          ) : (
            <label className="inline-flex cursor-pointer select-none items-center gap-[8px] text-[12px] leading-[18px] text-ink-secondary">
              <input
                type="checkbox"
                data-testid="onboarding-dont-show-checkbox"
                checked={dontShowAgain}
                onChange={(e) => setDontShowAgain(e.target.checked)}
                className="sr-only"
              />
              <img src={iconShield} alt="" width={14} height={14} className="shrink-0" />
              <span>
                完成或跳过后直接进入工作台，不再连弹 6 页导览；随时可按 F1 在帮助中心重看导览
              </span>
            </label>
          )}

          <div className="flex flex-wrap items-center gap-[10px]">
            {manualPreview ? (
              <button
                type="button"
                data-testid="onboarding-later-btn"
                onClick={() => onDismiss(false)}
                className="inline-flex items-center justify-center rounded-[9px] border border-border-soft bg-surface px-[16px] py-[9px] text-[12.5px] font-medium leading-[19px] text-ink-secondary transition-colors hover:bg-subtle hover:text-ink-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40"
              >
                返回工作台
              </button>
            ) : !isProduction ? (
              <button
                type="button"
                data-testid="onboarding-demo-btn"
                onClick={() => onUseDemoMode(dontShowAgain)}
                className="inline-flex items-center justify-center gap-1.5 rounded-[9px] border border-border-soft bg-surface px-[16px] py-[9px] text-[12.5px] font-medium leading-[19px] text-ink-secondary transition-colors hover:bg-subtle hover:text-ink-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40"
              >
                <FlaskConical className="h-3.5 w-3.5 text-status-warning" />
                <span>跳过，先用演示模式体验</span>
              </button>
            ) : (
              <button
                type="button"
                data-testid="onboarding-later-btn"
                onClick={() => onDismiss(dontShowAgain)}
                className="inline-flex items-center justify-center rounded-[9px] border border-border-soft bg-surface px-[16px] py-[9px] text-[12.5px] font-medium leading-[19px] text-ink-secondary transition-colors hover:bg-subtle hover:text-ink-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40"
              >
                跳过，直接进入工作台
              </button>
            )}

            <button
              type="button"
              data-testid="onboarding-configure-btn"
              onClick={() => onConfigureModels(dontShowAgain)}
              className="inline-flex items-center justify-center gap-1.5 rounded-[9px] bg-brand px-[18px] py-[9px] text-[12.5px] font-medium leading-[19px] text-white transition-colors hover:bg-brand-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40"
            >
              <span>{modelsReady ? '前往系统设置 →' : '前往配置云端 / 本地模型 →'}</span>
            </button>
          </div>
        </footer>
      </div>
    </section>
  );
}
