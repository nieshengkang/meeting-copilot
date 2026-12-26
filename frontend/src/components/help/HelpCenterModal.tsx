import { useState } from 'react';
import { ArrowUpRight, Play } from 'lucide-react';
import art from '../../assets/xiaoqi/s05-hero-orb-art.png';
import { useSettingsStore } from '../../stores/settingsStore';
import {
  DataSendScopeList,
  DataSendTargetSummaryList,
  classifyServiceConfiguration,
  serviceConfigurationKindLabel,
} from '../meeting/PrivacyConsentModal';
import {
  Badge,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  cn,
} from '../ui';

export interface HelpCenterModalProps {
  open: boolean;
  appVersion: string | null;
  onOpenChange: (open: boolean) => void;
  onReplayTour: () => void;
  onOpenWelcome?: () => void;
  onOpenSettings?: (section: 'appearance' | 'scope') => void;
}

type HelpTab = 'tour' | 'shortcuts' | 'privacy' | 'faq';

const SHORTCUTS: ReadonlyArray<{ keys: string; desc: string; }> = [
  { keys: 'Ctrl + K', desc: '快捷操作' },
  { keys: 'Ctrl + Shift + Q', desc: '聚焦会议页追问' },
  { keys: 'Alt + Shift + M', desc: '显示或隐藏悬浮窗' },
  { keys: 'Alt + Shift + R', desc: '开始、暂停或继续记录' },
  { keys: 'Alt + Shift + E', desc: '立即解释' },
  { keys: 'Alt + Shift + Q', desc: '在悬浮窗中追问' },
  { keys: 'Alt + Shift + B', desc: '标疑最新解释' },
  { keys: 'Alt + Shift + H', desc: '隐藏所有窗口' },
  { keys: 'Esc', desc: '逐层返回' },
];

const FAQS: ReadonlyArray<{ q: string; a: string; }> = [
  {
    q: '会中勾选新的知识库后，为什么旧的解释卡片没有变化？',
    a: '会中更新知识库作用域后，仅对后续新生成的解释、手动重新生成和会中追问生效；已完成和正在流式生成的卡片保持原作用域，避免内容跳变。',
  },
  {
    q: '不勾选任何知识库可以开始会议吗？',
    a: '可以。空选择表示默认检索全部已启用知识库；即使全部知识库停用，也可以正常开始会议，系统会在“和以往需求的关系”中提示未找到相关内容。',
  },
  {
    q: '流式输出时我往上翻看历史卡片，会被拉回底部吗？',
    a: '不会。手动上滑超过阈值后会立即暂停自动跟随，并显示“有新内容 · 回到最新”浮动按钮，点击或自行回到底部后恢复跟随。',
  },
  {
    q: '产品导览什么时候会自动弹出？',
    a: '首次安装会看到欢迎页。更新版本后首次启动时会提示导览，完成或跳过后，可随时在帮助中心重看。',
  },
];

export function HelpCenterModal({
  open,
  appVersion,
  onOpenChange,
  onReplayTour,
  onOpenWelcome,
  onOpenSettings,
}: HelpCenterModalProps) {
  const [activeTab, setActiveTab] = useState<HelpTab>('tour');
  const settings = useSettingsStore((state) => state.settings);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-testid="help-center-modal" className="max-h-[90vh] max-w-[698px] gap-4 overflow-hidden rounded-2xl p-[26px] [grid-template-rows:auto_auto_minmax(0,1fr)]">
        <DialogHeader>
          <div className="flex items-center gap-2">
            <DialogTitle className="text-xl font-semibold text-ink-primary">
              帮助中心
            </DialogTitle>
            {appVersion ? (
              <Badge variant="default" size="sm" shape="pill" className="tabular-nums-strict">
                v{appVersion}
              </Badge>
            ) : null}
          </div>
          <DialogDescription className="sr-only">
            随时重看 6 页产品导览、快捷键速查、本地隐私说明与常见问题。
          </DialogDescription>
        </DialogHeader>

        {/* Tabs */}
        <div
          role="tablist"
          aria-label="帮助中心分类"
          className="flex gap-6 border-b border-hairline text-sm"
        >
          {(
            [
              { id: 'tour', label: '产品导览' },
              { id: 'shortcuts', label: '快捷键' },
              { id: 'privacy', label: '隐私与安全' },
              { id: 'faq', label: '常见问题' },
            ] as const
          ).map((tab) => {
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={active}
                data-testid={`help-tab-${tab.id}`}
                onClick={() => setActiveTab(tab.id)}
                className={cn(
                  '-mb-px inline-flex items-center justify-center border-b-2 py-3 font-medium transition-colors',
                  active
                    ? 'border-brand text-brand'
                    : 'border-transparent text-ink-secondary hover:text-ink-primary',
                )}
              >
                <span>{tab.label}</span>
              </button>
            );
          })}
        </div>

        {/* Body */}
        <div className="min-h-0 space-y-4 overflow-y-auto text-sm">
          {activeTab === 'tour' ? (
            <>
              <div className="relative isolate overflow-hidden rounded-xl bg-brand-soft px-8 py-9">
                <img src={art} alt="" className="pointer-events-none absolute -right-12 top-0 -z-10 h-full w-[55%] object-contain" />
                <h3 className="text-xl font-semibold">认识 Meeting Copilot</h3>
                <p className="mt-2 text-sm text-ink-secondary">六步熟悉从开会到整理纪要的流程。</p>
                <Button variant="primary" className="mt-5" data-testid="help-replay-tour-btn" onClick={() => { onOpenChange(false); onReplayTour(); }}>
                  <Play size={15} />重看导览
                </Button>
              </div>
              {onOpenWelcome && <div className="flex items-center justify-between">
                重新检查语音、模型与资料准备
                <Button variant="ghost" data-testid="help-open-welcome-btn" onClick={() => { onOpenChange(false); onOpenWelcome(); }}>
                  <ArrowUpRight size={16} />查看欢迎页
                </Button>
              </div>}
            </>
          ) : null}

          {activeTab === 'shortcuts' ? (
            <div>
              {SHORTCUTS.map((item) => (
                <div
                  key={item.keys}
                  className="flex items-center justify-between gap-4 py-2.5"
                >
                  <span className="text-ink-secondary">{item.desc}</span>
                  <kbd className="shrink-0 rounded-md border border-border-soft bg-surface px-2 py-0.5 font-sans text-xs shadow-soft font-semibold text-ink-primary">
                    {item.keys}
                  </kbd>
                </div>
              ))}
              <div className="mt-3 flex items-center justify-between gap-3 border-t border-hairline pt-4 text-xs text-ink-muted">
                显示默认按键组合，自定义设置优先。
                {onOpenSettings && <Button variant="ghost" size="sm" onClick={() => { onOpenChange(false); onOpenSettings('appearance'); }}>修改全局快捷键<ArrowUpRight size={15} /></Button>}
              </div>
            </div>
          ) : null}

          {activeTab === 'privacy' ? (
            <div className="space-y-3">
              <h3 className="text-base font-semibold">哪些数据留在电脑上？</h3>
              <p className="text-ink-secondary">转写、纪要和知识库保存在本机，密钥由 Windows 加密。本机引擎只监听 127.0.0.1 的随机端口。默认不保存原始录音，请在开始记录前征得参会人同意。</p>
              <div data-testid="help-privacy-data-scope" className="space-y-3 border-t border-hairline pt-4 text-ink-secondary">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-ink-primary">数据发送范围</h3>
                  <span className="text-[11px] text-ink-muted">
                    当前服务配置：{serviceConfigurationKindLabel(classifyServiceConfiguration(settings))}
                  </span>
                </div>
                <p>本地保存不等于本地处理。下列内容会按当前服务配置发送至对应目标。</p>
                <DataSendTargetSummaryList settings={settings} testIdPrefix="help-target" variant="rows" />
                <DataSendScopeList settings={settings} mode="all" testIdPrefix="help-send-scope" variant="rows" />
                <p className="text-[11px] text-ink-muted">
                  热词只发送术语和标题词条，不发送文档正文。文档分块、检索证据等仍可能发送正文。使用自定义地址时，请核对服务实际部署位置。
                </p>
              </div>
              {onOpenSettings && <Button onClick={() => { onOpenChange(false); onOpenSettings('scope'); }}>查看各项发送范围<ArrowUpRight size={15} /></Button>}
            </div>
          ) : null}

          {activeTab === 'faq' ? (
            <div className="divide-y divide-hairline">
              {FAQS.map((item) => (
                <div
                  key={item.q}
                  className="space-y-1 py-4 first:pt-1 last:pb-1"
                >
                  <div className="font-semibold text-ink-primary">{item.q}</div>
                  <p className="leading-relaxed text-ink-secondary">{item.a}</p>
                </div>
              ))}
            </div>
          ) : null}
        </div>
      </DialogContent>
    </Dialog>
  );
}
