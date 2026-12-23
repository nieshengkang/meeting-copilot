import { useState } from 'react';
import { BookOpen, HelpCircle, Keyboard, ShieldCheck, Sparkles } from 'lucide-react';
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
}

type HelpTab = 'tour' | 'shortcuts' | 'privacy' | 'faq';

const SHORTCUTS: ReadonlyArray<{ keys: string; desc: string }> = [
  { keys: 'Ctrl + K', desc: '打开全局命令面板，快速切换页面或常用操作' },
  { keys: 'Ctrl + Shift + Q', desc: '会议页内快速聚焦底部追问输入框' },
  { keys: 'Ctrl + Shift + M', desc: '切换置顶悬浮窗显示/隐藏' },
  { keys: 'Esc', desc: '逐层关闭弹窗、抽屉或退出单模块全屏' },
  { keys: '← / →', desc: '在产品导览弹窗中切换上一页 / 下一页' },
];

const FAQS: ReadonlyArray<{ q: string; a: string }> = [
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
    a: '仅在首次安装以及每次应用版本更新后的首次启动时自动展示一次；同一版本点击完成或跳过后不再弹出，可随时在帮助中心重看。',
  },
];

export function HelpCenterModal({
  open,
  appVersion,
  onOpenChange,
  onReplayTour,
  onOpenWelcome,
}: HelpCenterModalProps) {
  const [activeTab, setActiveTab] = useState<HelpTab>('tour');
  const settings = useSettingsStore((state) => state.settings);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-testid="help-center-modal" className="max-w-2xl gap-4 p-6">
        <DialogHeader>
          <div className="flex items-center gap-2">
            <HelpCircle className="h-5 w-5 text-brand dark:text-brand-hover" />
            <DialogTitle className="text-lg font-semibold text-ink-primary">
              帮助中心与操作手册
            </DialogTitle>
            {appVersion ? (
              <Badge variant="default" size="sm" shape="pill" className="tabular-nums-strict">
                v{appVersion}
              </Badge>
            ) : null}
          </div>
          <DialogDescription className="text-xs text-ink-secondary">
            随时重看 6 页产品导览、快捷键速查、本地隐私说明与常见问题。
          </DialogDescription>
        </DialogHeader>

        {/* Tabs */}
        <div
          role="tablist"
          aria-label="帮助中心分类"
          className="inline-flex rounded-lg bg-subtle p-1 text-xs"
        >
          {(
            [
              { id: 'tour', label: '产品导览', icon: BookOpen },
              { id: 'shortcuts', label: '快捷键', icon: Keyboard },
              { id: 'privacy', label: '隐私与安全', icon: ShieldCheck },
              { id: 'faq', label: '常见问题', icon: HelpCircle },
            ] as const
          ).map((tab) => {
            const Icon = tab.icon;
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
                  'inline-flex flex-1 items-center justify-center gap-1.5 rounded-md px-3 py-1.5 font-medium transition-colors',
                  active
                    ? 'bg-surface text-brand shadow-soft dark:text-brand-hover'
                    : 'text-ink-secondary hover:text-ink-primary',
                )}
              >
                <Icon className="h-3.5 w-3.5" />
                <span>{tab.label}</span>
              </button>
            );
          })}
        </div>

        {/* Body */}
        <div className="min-h-[220px] space-y-3 text-xs">
          {activeTab === 'tour' ? (
            <div className="rounded-xl border border-hairline bg-subtle/45 p-4 space-y-3">
              <div className="flex items-start gap-3">
                <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-brand-soft text-brand dark:text-brand-hover">
                  <Sparkles className="h-5 w-5" />
                </div>
                <div className="space-y-1">
                  <h3 className="text-sm font-semibold text-ink-primary">
                    6 页核心功能产品导览
                  </h3>
                  <p className="leading-relaxed text-ink-secondary">
                    快速了解实时会议三栏工作台、知识库作用域切换、人话解释与可信出处、历史纪要导出及本地安全机制。从此处重看不会修改已看版本记录。
                  </p>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  variant="primary"
                  size="sm"
                  data-testid="help-replay-tour-btn"
                  onClick={() => {
                    onOpenChange(false);
                    onReplayTour();
                  }}
                >
                  重新查看产品导览
                </Button>
                {onOpenWelcome ? (
                  <Button
                    variant="secondary"
                    size="sm"
                    data-testid="help-open-welcome-btn"
                    onClick={() => {
                      onOpenChange(false);
                      onOpenWelcome();
                    }}
                  >
                    查看首次欢迎引导页
                  </Button>
                ) : null}
              </div>
            </div>
          ) : null}

          {activeTab === 'shortcuts' ? (
            <div className="divide-y divide-hairline rounded-xl border border-hairline bg-surface">
              {SHORTCUTS.map((item) => (
                <div
                  key={item.keys}
                  className="flex items-center justify-between gap-4 px-4 py-2.5"
                >
                  <span className="text-ink-secondary">{item.desc}</span>
                  <kbd className="shrink-0 rounded-md border border-border-soft bg-subtle px-2 py-0.5 font-mono text-[11px] font-semibold text-ink-primary">
                    {item.keys}
                  </kbd>
                </div>
              ))}
            </div>
          ) : null}

          {activeTab === 'privacy' ? (
            <div className="space-y-3">
              <ul className="space-y-2 rounded-xl border border-hairline bg-subtle/45 p-4 text-ink-secondary">
                <li>• 本地后端仅监听 <code className="rounded bg-surface px-1 py-0.5 text-ink-primary">127.0.0.1</code> 随机端口，全部受控接口均校验会话令牌。</li>
                <li>• 云端 API Key 使用本机系统原生加密（Windows DPAPI）落盘保护，严禁明文写入配置或日志。</li>
                <li>• 监听会议时默认不保存原始录音文件，转写与纪要均存储在本地工作目录。</li>
                <li>• 未配置云端密钥或处于模拟回放时，界面始终透明展示「演示模式」提示。</li>
              </ul>
              <div data-testid="help-privacy-data-scope" className="space-y-2 rounded-xl border border-hairline bg-subtle/45 p-4 text-ink-secondary">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-ink-primary">数据发送范围（按当前服务配置）</h3>
                  <span className="text-[11px] text-ink-muted">
                    当前服务配置：{serviceConfigurationKindLabel(classifyServiceConfiguration(settings))}
                  </span>
                </div>
                <p>本地保存不等于本地处理：转写、纪要与知识库文件保存在本机，但下列内容会按当前服务配置发送至对应目标。</p>
                <DataSendTargetSummaryList settings={settings} testIdPrefix="help-target" />
                <DataSendScopeList settings={settings} mode="all" testIdPrefix="help-send-scope" />
                <p className="text-[11px] text-ink-muted">
                  热词只发送术语 / 标题级词条且不发送文档正文；文档分块、证据等其它链路仍会发送正文，不能把热词边界扩大为所有链路都不发正文。
                </p>
              </div>
            </div>
          ) : null}

          {activeTab === 'faq' ? (
            <div className="space-y-2.5 max-h-[260px] overflow-y-auto pr-1">
              {FAQS.map((item) => (
                <div
                  key={item.q}
                  className="rounded-xl border border-hairline bg-subtle/45 p-3 space-y-1"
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
