import { useState } from 'react';
import { ArrowRight, Check, FlaskConical } from 'lucide-react';
import brandEmblem from '../assets/xiaoqi/brand-emblem.png';
import s05HeroOrbArt from '../assets/xiaoqi/s05-hero-orb-art.png';
import s05StepIcon1 from '../assets/xiaoqi/s05-step-icon-1.png';
import s05StepIcon2 from '../assets/xiaoqi/s05-step-icon-2.png';
import s05StepIcon3 from '../assets/xiaoqi/s05-step-icon-3.png';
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
 * Xiaoqi Screen 05 — Immersive AI First-Launch Welcome Portal.
 * Preserves `onboarding-modal`, `first-launch-welcome`, `onboarding-*`, and
 * `first-launch-*` testids so existing onboarding & tour suppression suites stay green.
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
      badge: modelsReady ? '已配置模型' : '主力推荐',
      checked: modelsReady,
      icon: s05StepIcon1,
      iconAlt: 'ASR & LLM',
      cardClass:
        'border-[1.5px] border-[#93B8F9] bg-[linear-gradient(180deg,#F0F6FF_0%,#F9FBFF_100%)] shadow-[0_6px_18px_rgba(37,99,235,0.08)] dark:border-brand/60 dark:bg-surface',
      pillClass: modelsReady
        ? 'border-[#BBF7D0] bg-[#DCFCE7] text-[#15803D] dark:border-status-success/40 dark:bg-success-soft dark:text-status-success'
        : 'border-[#C7DCFE] bg-[#E0ECFF] text-[#2563EB] dark:border-brand/40 dark:bg-brand-soft dark:text-brand-bright',
      title: '接入语音识别与大模型',
      desc: isProduction
        ? '推荐火山引擎豆包 Seed-ASR 2.0 与通义千问，支持 100 词动态热词。'
        : '推荐火山豆包 Seed-ASR 2.0 与通义千问，支持 100 词动态热词。',
      footer: 'Windows DPAPI 本机加密存储',
      ctaTestId: 'first-launch-step1-btn',
      ctaLabel: modelsReady ? '调整模型与密钥' : '立即配置模型',
      onClick: () => onConfigureModels(dontShowAgain),
    },
    {
      num: 'STEP 02',
      badge: docsReady ? `已导入 ${kbDocCount} 篇文档` : '会前加分',
      checked: docsReady,
      icon: s05StepIcon2,
      iconAlt: 'Knowledge Base',
      cardClass:
        'border border-[#C6ECDF] bg-[linear-gradient(180deg,#EFFCF7_0%,#F8FDFA_100%)] shadow-[0_4px_14px_rgba(15,23,42,0.035)] dark:border-hairline dark:bg-surface',
      pillClass: docsReady
        ? 'border-[#BBF7D0] bg-[#DCFCE7] text-[#15803D] dark:border-status-success/40 dark:bg-success-soft dark:text-status-success'
        : 'border-[#BDEBD9] bg-[#DEF7EC] text-[#0F9488] dark:border-status-success/30 dark:bg-success-soft dark:text-status-success',
      title: '导入项目文档与术语表',
      desc: '支持 Word / Excel / PDF 等 7 类文档，历史出处精准溯源。',
      footer: '零幻觉 · 本地向量 + BM25 检索',
      ctaTestId: 'first-launch-import-kb-btn',
      ctaLabel: docsReady ? '管理项目知识库' : '导入首批文档',
      onClick: () => onImportDocs(dontShowAgain),
    },
    {
      num: 'STEP 03',
      badge: audioReady ? '已就绪' : '开会前检查',
      checked: audioReady,
      icon: s05StepIcon3,
      iconAlt: 'Audio Loopback',
      cardClass:
        'border border-[#E2D5FC] bg-[linear-gradient(180deg,#F6F1FF_0%,#FAF8FF_100%)] shadow-[0_4px_14px_rgba(15,23,42,0.035)] dark:border-hairline dark:bg-surface',
      pillClass: audioReady
        ? 'border-[#BBF7D0] bg-[#DCFCE7] text-[#15803D] dark:border-status-success/40 dark:bg-success-soft dark:text-status-success'
        : 'border-[#DDD0FC] bg-[#EDE7FE] text-[#7C3AED] dark:border-violet-400/30 dark:bg-violet-soft dark:text-violet-300',
      title: '声卡回环与防共享隐身',
      desc: audioDeviceHint
        ? `已识别本机音频（${audioDeviceHint}），自动分离双路音频并开启防录屏防共享。`
        : '自动分离他人与我双路音频，置顶浮窗默认防录屏防共享。',
      footer: '45s 内存环 · 不留存原始音频',
      ctaTestId: 'first-launch-audio-btn',
      ctaLabel: '查看声卡与快捷键',
      onClick: () => onCheckAudio(dontShowAgain),
    },
  ] as const;

  const workflowSteps = [
    { num: '01', label: '配置密钥' },
    { num: '02', label: '导入 PRD' },
    { num: '03', label: '开启隐身浮窗' },
    { num: '04', label: '会后沉淀纪要' },
  ] as const;

  return (
    <section
      data-testid="onboarding-modal"
      aria-label="欢迎使用 Meeting Copilot 首次引导"
      className="flex min-h-full w-full flex-1 flex-col justify-center bg-[#F6F8FC] px-[26px] py-[18px] dark:bg-canvas"
    >
      <div
        data-testid="first-launch-welcome"
        className="mx-auto flex w-full max-w-[1080px] flex-col gap-[16px] mc-card-enter"
      >
        {/* Top Translucent Hero Card with 3D Orb & PRD Decoration */}
        <section className="relative flex min-h-[244px] items-center overflow-hidden rounded-[16px] border border-white/95 bg-[linear-gradient(112deg,#EAF2FE_0%,#EFF4FE_46%,#ECE8FE_100%)] px-[34px] py-[22px] shadow-[0_10px_28px_rgba(37,99,235,0.06),inset_0_1px_0_rgba(255,255,255,0.9)] dark:border-hairline dark:bg-[linear-gradient(112deg,#182236_0%,#1C1F26_58%,#221F35_100%)]">
          <img
            src={s05HeroOrbArt}
            alt=""
            aria-hidden="true"
            className="pointer-events-none absolute right-0 top-0 z-[1] h-full w-auto max-w-[46%] select-none object-contain object-right"
          />

          <div className="relative z-[2] flex max-w-[590px] flex-col">
            <div className="mb-[14px] flex items-center gap-[12px]">
              <img
                src={brandEmblem}
                alt=""
                aria-hidden="true"
                className="h-[40px] w-[40px] shrink-0 rounded-[11px] object-cover shadow-[0_6px_14px_rgba(37,99,235,0.25)]"
              />
              <span className="inline-flex h-[30px] items-center rounded-full border border-[#DDE7F5] bg-white/[0.88] px-[14px] text-[12.5px] font-semibold text-[#334155] shadow-[0_2px_8px_rgba(15,23,42,0.04)] dark:border-hairline dark:bg-surface/90 dark:text-ink-primary">
                首次使用引导 · 3 分钟完成会前就绪
              </span>
            </div>

            <h1 className="mb-[10px] text-[28px] font-bold leading-[1.2] tracking-[-0.025em] text-[#0F172A] sm:text-[32px] dark:text-ink-primary">
              你好，欢迎使用 Meeting Copilot
            </h1>

            <p className="mb-[20px] text-[13.5px] leading-[1.55] text-[#475569] dark:text-ink-secondary">
              您的本地需求评审副驾驶 · 无需机器人入会，实时双声道翻译与知识库溯源
            </p>

            <div className="flex flex-wrap items-center gap-[12px]">
              <button
                type="button"
                data-testid="onboarding-configure-btn"
                onClick={() => onConfigureModels(dontShowAgain)}
                className="xiaoqi-btn-primary inline-flex h-[42px] items-center gap-[8px] rounded-[10px] px-[22px] text-[14px] font-semibold transition-opacity hover:opacity-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40"
              >
                <span>{modelsReady ? '前往系统设置' : '前往配置云端 / 本地模型'}</span>
                <ArrowRight className="h-[16px] w-[16px]" aria-hidden="true" />
              </button>

              {manualPreview ? (
                <button
                  type="button"
                  data-testid="onboarding-later-btn"
                  onClick={() => onDismiss(false)}
                  className="inline-flex h-[42px] items-center justify-center rounded-[10px] border border-[#CFD8E6] bg-white px-[22px] text-[14px] font-semibold text-[#1E293B] shadow-[0_2px_6px_rgba(15,23,42,0.04)] transition-colors hover:bg-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 dark:border-border-soft dark:bg-surface dark:text-ink-primary"
                >
                  返回工作台
                </button>
              ) : !isProduction ? (
                <button
                  type="button"
                  data-testid="onboarding-demo-btn"
                  onClick={() => onUseDemoMode(dontShowAgain)}
                  className="inline-flex h-[42px] items-center justify-center gap-1.5 rounded-[10px] border border-[#CFD8E6] bg-white px-[22px] text-[14px] font-semibold text-[#1E293B] shadow-[0_2px_6px_rgba(15,23,42,0.04)] transition-colors hover:bg-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 dark:border-border-soft dark:bg-surface dark:text-ink-primary"
                >
                  <FlaskConical className="h-4 w-4 text-status-warning" aria-hidden="true" />
                  <span>先用演示模式体验</span>
                </button>
              ) : (
                <button
                  type="button"
                  data-testid="onboarding-later-btn"
                  onClick={() => onDismiss(dontShowAgain)}
                  className="inline-flex h-[42px] items-center justify-center rounded-[10px] border border-[#CFD8E6] bg-white px-[22px] text-[14px] font-semibold text-[#1E293B] shadow-[0_2px_6px_rgba(15,23,42,0.04)] transition-colors hover:bg-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 dark:border-border-soft dark:bg-surface dark:text-ink-primary"
                >
                  跳过，直接进入工作台
                </button>
              )}
            </div>
          </div>
        </section>

        {/* 3 Gradient Step Cards with STEP Badges */}
        <section className="grid w-full grid-cols-1 gap-[16px] lg:grid-cols-3">
          {stepCards.map((card) => (
            <div
              key={card.num}
              className={cn(
                'flex min-h-[214px] flex-col rounded-[16px] px-[20px] pb-[16px] pt-[18px] transition-shadow hover:shadow-glass',
                card.cardClass,
              )}
            >
              <div className="mb-[14px] flex items-start justify-between gap-2">
                <img
                  src={card.icon}
                  alt={card.iconAlt}
                  className="h-[52px] w-[52px] shrink-0 rounded-[13px] object-cover"
                />
                <span
                  className={cn(
                    'inline-flex items-center gap-1 rounded-full border px-[11px] py-[4px] text-[11.5px] font-semibold leading-[16px]',
                    card.pillClass,
                  )}
                >
                  {card.checked ? <Check className="h-3 w-3 shrink-0" aria-hidden="true" /> : null}
                  <span>
                    {card.num} · {card.badge}
                  </span>
                </span>
              </div>

              <h2 className="mb-[7px] text-[16.5px] font-bold leading-[1.3] tracking-[-0.01em] text-[#0F172A] dark:text-ink-primary">
                {card.title}
              </h2>

              <p className="mb-[14px] text-[13px] leading-[1.55] text-[#475569] dark:text-ink-secondary">
                {card.desc}
              </p>

              <div className="mt-auto flex items-center justify-between gap-2 pt-1 text-[12px] text-[#64748B] dark:text-ink-muted">
                <span className="truncate">{card.footer}</span>
                <button
                  type="button"
                  data-testid={card.ctaTestId}
                  aria-label={card.ctaLabel}
                  title={card.ctaLabel}
                  onClick={card.onClick}
                  className="xiaoqi-expand-circle inline-flex h-[28px] w-[28px] shrink-0 items-center justify-center shadow-soft transition-colors hover:border-brand/50 hover:text-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40"
                >
                  <ArrowRight className="h-[13px] w-[13px]" aria-hidden="true" />
                </button>
              </div>
            </div>
          ))}
        </section>

        {/* Bottom 4-Step Progress Workflow + Local DPAPI Status Bar */}
        <section className="overflow-hidden rounded-[14px] border border-[#DCE5F2] bg-surface shadow-[0_4px_14px_rgba(15,23,42,0.035)] dark:border-hairline">
          <div className="flex flex-wrap items-center justify-between gap-[12px] border-b border-[#EEF2F7] px-[22px] py-[12px] dark:border-hairline">
            {workflowSteps.map((step, idx) => (
              <div key={step.num} className="contents">
                <div className="flex items-center gap-[9px] whitespace-nowrap text-[13.5px] font-semibold text-[#1E293B] dark:text-ink-primary">
                  <span className="tabular-nums-strict inline-flex h-[24px] w-[24px] shrink-0 items-center justify-center rounded-full bg-[#E8F0FE] text-[11.5px] font-bold text-[#2563EB] dark:bg-brand-soft dark:text-brand-bright">
                    {step.num}
                  </span>
                  <span>{step.label}</span>
                </div>
                {idx < workflowSteps.length - 1 ? (
                  <div
                    aria-hidden="true"
                    className="hidden min-w-[36px] flex-1 items-center md:flex"
                  >
                    <div className="-mr-[3px] h-[1.5px] flex-1 bg-[#CBD5E1] dark:bg-border-soft" />
                    <svg width="10" height="14" viewBox="0 0 10 14" fill="none">
                      <path
                        d="M2 3 L8 7 L2 11"
                        stroke="#94A3B8"
                        strokeWidth="1.5"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      />
                    </svg>
                  </div>
                ) : null}
              </div>
            ))}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 bg-[#FAFCFF] px-[22px] py-[9px] text-[12px] text-[#64748B] dark:bg-subtle dark:text-ink-muted">
            <div className="flex items-center gap-[8px]">
              <span
                aria-hidden="true"
                className="h-[7px] w-[7px] shrink-0 rounded-full bg-[#22C55E]"
              />
              <span>本地引擎就绪 · Windows DPAPI 加密已激活</span>
            </div>

            {manualPreview ? (
              <span className="text-[11.5px] text-ink-secondary">
                当前为手动重看模式，返回工作台不会影响已有配置与引导状态
              </span>
            ) : (
              <label className="inline-flex cursor-pointer select-none items-center gap-[6px] text-[11.5px] text-ink-secondary hover:text-ink-primary">
                <input
                  type="checkbox"
                  data-testid="onboarding-dont-show-checkbox"
                  checked={dontShowAgain}
                  onChange={(e) => setDontShowAgain(e.target.checked)}
                  className="h-3.5 w-3.5 rounded border-border-soft text-brand focus:ring-brand/30"
                />
                <span>完成或跳过后直接进入工作台（随时可按 F1 重看引导）</span>
              </label>
            )}
          </div>
        </section>
      </div>
    </section>
  );
}
