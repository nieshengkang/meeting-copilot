import { useEffect, useState } from 'react';
import { AudioLines, CheckCircle2, ChevronLeft, ChevronRight, FileText, Mic, ShieldCheck, Volume2 } from 'lucide-react';
import tourManifest from '../../assets/onboarding/tour-manifest.json';
import { Ling } from '../Ling';
import {
  Badge,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  cn,
} from '../ui';

export interface TourCallout {
  number: number;
  xPct: number;
  yPct: number;
  label: string;
  detail: string;
}

export interface TourPageItem {
  id: string;
  pageNumber: number;
  title: string;
  description: string;
  imageFile: string;
  alt: string;
  callouts: TourCallout[];
}

export interface TourManifestData {
  tourVersion: string;
  themeCoverage: string;
  themeCoverageNote: string;
  maxTotalBytes: number;
  pages: TourPageItem[];
}

export const PRODUCT_TOUR_MANIFEST: TourManifestData = tourManifest;

// Compact, non-interactive examples stay readable at the minimum desktop size.
function TourPreview({ index }: { index: number; }) {
  const sections = [
    <div className="relative isolate flex h-full flex-col justify-center overflow-hidden bg-gradient-to-br from-brand-soft via-brand-soft to-sky-200/50 px-9">
      <Ling pose="hello" size={253} className="absolute right-7 -z-10 h-[92%] w-[43%] object-contain" />
      <span className="mb-2 flex items-center gap-2 text-sm font-semibold text-brand"><AudioLines size={18} />Meeting Copilot</span>
      <strong className="mb-6 text-2xl">和小聆一起准备评审</strong>
      {['检查声音来源', '连接语音和解释模型', '导入参考文档（可选）'].map(label => <span key={label} className="my-1 flex items-center gap-2 text-sm"><CheckCircle2 size={16} className="text-status-success" />{label}</span>)}
    </div>,
    <div className="grid h-full grid-cols-3 divide-x divide-hairline">
      <div className="space-y-3 p-4"><h4 className="font-semibold">实时转写</h4>
        <p className="text-speaker-purple">林晓　18:32</p>
        <p>灰度只开 10%，超时改走白名单吗？</p>
        <p className="text-speaker-teal">陈远　18:42</p>
        <p>我周五前补一组压测数据。</p>
      </div>
      <div className="space-y-3 p-4"><h4 className="font-semibold">人话解释</h4>
        <strong className="block text-base">灰度期间的超时处理</strong>
        <p>是否改用白名单，还需要看压测结果。</p>
        <p className="rounded-lg bg-brand-soft p-2 text-brand">订单风控规则 v2.1<br />§3.2 超时处理</p>
      </div>
      <div className="space-y-3 p-4"><h4 className="font-semibold">随行追问　<span className="text-ink-muted">PRD 原文</span></h4>
        <p className="rounded-lg bg-brand-soft p-3 text-brand">原来的规则怎么写？</p>
        <div className="flex items-start gap-2"><Ling pose="listen" size={28} className="shrink-0" /><p>超过 200 ms 先放行，再异步告警。[#1]</p></div>
        <p className="text-xs text-brand">[#1] 订单风控规则 v2.1 · 3.2</p>
      </div>
    </div>,
    <div className="p-6">
      <div className="flex items-center justify-between"><h4 className="text-lg font-semibold">交易平台</h4><span className="rounded-lg bg-brand px-3 py-2 text-white">＋ 导入文档</span></div>
      <div className="mt-4 flex gap-6 border-b border-hairline pb-3"><strong className="text-brand">文档管理</strong><span>术语表</span><span>检索测试</span></div>
      {['订单风控规则 v2.1.docx', '灰度名单字段.xlsx', '接口超时说明.md'].map(name => (
        <div key={name} className="flex items-center gap-3 border-b border-hairline py-3"><FileText size={16} className="text-brand" />{name}<span className="ml-auto text-status-success">已就绪</span></div>
      ))}
    </div>,
    <div className="flex h-full items-center justify-center bg-subtle p-5">
      <div className="w-full max-w-md space-y-4 rounded-xl border border-hairline bg-surface p-5">
        <h4 className="flex items-center gap-2 text-base font-semibold"><ShieldCheck size={18} className="text-brand" />开始监听前</h4>
        <p>请征得参会人同意，并核对数据发送范围。</p>
        <p className="flex items-center gap-3"><Volume2 size={16} />系统声音 · 他人<span className="ml-auto text-status-success">开启</span></p>
        <p className="flex items-center gap-3"><Mic size={16} />麦克风 · 我<span className="ml-auto text-ink-muted">关闭</span></p>
        <div className="flex justify-end border-t border-hairline pt-3"><span className="rounded-lg bg-brand px-3 py-2 text-white">我已知晓，开始监听</span></div>
      </div>
    </div>,
    <div className="grid h-full grid-cols-2 divide-x divide-hairline">
      <div className="space-y-4 p-5"><h4 className="font-semibold">和以往需求的关系</h4>
        <p>旧版规定超时后先放行。[#1]</p><p>本次是否改用白名单仍在讨论中。</p>
        <div className="rounded-lg bg-brand-soft p-3 text-brand"><FileText size={16} className="mb-2" />[#1] 订单风控规则 v2.1.docx<br />§3.2 超时处理</div>
      </div>
      <div className="space-y-4 p-5"><h4 className="font-semibold">原文</h4><p className="text-ink-muted">交易平台 · 订单风控规则 v2.1.docx</p><strong className="block">§3.2 超时处理</strong>
        <p className="border-l-2 border-brand bg-brand-soft p-3">超过 200 ms 先放行，异步告警。</p>
      </div>
    </div>,
    <div className="p-6">
      <div className="flex items-center justify-between"><h4 className="text-lg font-semibold">订单风控 v2.3 需求评审</h4><span className="rounded-lg border border-hairline px-3 py-1.5">导出 Markdown　⌄</span></div>
      <div className="my-5 flex gap-6 border-b border-hairline pb-3"><strong className="text-brand">会议纪要</strong> <span>完整转写</span><span>行动项</span></div>
      <strong>待确认事项</strong><p className="mb-5 mt-1.5">10% 灰度期间超时是否改用白名单，尚未确定。</p>
      <strong>后续安排</strong><p className="mt-1.5">陈远周五前补压测数据。</p>
    </div>
  ];
  return <div className="overflow-hidden rounded-xl border border-hairline text-[13px] leading-[1.6]">
    <div className="flex items-center gap-2 border-b border-hairline bg-subtle px-4 py-2 text-xs text-ink-secondary">
      <AudioLines size={15} className="text-brand" />Meeting Copilot<span className="ml-auto">操作示例</span>
    </div>
    <div key={index} className="h-[282px] overflow-auto">{sections[index]}</div>
  </div>;
}

export interface ProductTourModalProps {
  open: boolean;
  appVersion: string | null;
  mode: 'auto' | 'manual';
  onComplete: () => void;
  onSkip: () => void;
}

export function ProductTourModal({
  open,
  appVersion,
  mode,
  onComplete,
  onSkip,
}: ProductTourModalProps) {
  const pages = PRODUCT_TOUR_MANIFEST.pages;
  const [pageIndex, setPageIndex] = useState(0);

  useEffect(() => {
    if (open) {
      setPageIndex(0);
    }
  }, [open]);

  const currentPage = pages[pageIndex] ?? pages[0];
  const isFirst = pageIndex === 0;
  const isLast = pageIndex >= pages.length - 1;

  useEffect(() => {
    if (!open || typeof window === 'undefined') {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'ArrowRight') {
        event.preventDefault();
        setPageIndex((prev) => Math.min(pages.length - 1, prev + 1));
      } else if (event.key === 'ArrowLeft') {
        event.preventDefault();
        setPageIndex((prev) => Math.max(0, prev - 1));
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [open, pages.length]);

  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) {
          onSkip();
        }
      }}
    >
      <DialogContent
        data-testid="product-tour-modal"
        className="max-h-[calc(100dvh-28px)] max-w-[730px] gap-4 overflow-y-auto p-6"
      >
        <DialogHeader>
          <div className="flex items-center gap-3">
            <span className="text-lg font-semibold">产品导览</span>
            <Badge>{pageIndex + 1} / {pages.length}</Badge>
            {mode === 'manual' && appVersion ? <span className="text-xs text-ink-muted">v{appVersion}</span> : null}
          </div>
        </DialogHeader>
        <div data-testid={`product-tour-image-${currentPage.id}`}>
          <TourPreview index={pageIndex} />
        </div>
        <div className="space-y-2" aria-live="polite">
          <DialogTitle data-testid="product-tour-title" className="text-xl font-semibold text-ink-primary">{currentPage.title}</DialogTitle>
          <DialogDescription className="min-h-[45px] text-sm leading-relaxed text-ink-secondary">{currentPage.description}</DialogDescription>
        </div>
        {/* Footer: Progress Dots + Skip / Prev / Next / Finish */}
        <DialogFooter className="flex flex-col gap-3 border-t border-hairline pt-3 sm:flex-row sm:items-center sm:justify-between">
          <div
            className="flex items-center gap-1.5"
            role="tablist"
            aria-label="导览进度"
          >
            {pages.map((p, idx) => (
              <button
                key={p.id}
                type="button"
                role="tab"
                aria-selected={idx === pageIndex}
                aria-label={`跳转到第 ${idx + 1} 页：${p.title}`}
                data-testid={`product-tour-dot-${idx}`}
                onClick={() => setPageIndex(idx)}
                className={cn(
                  'h-2 rounded-full transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40',
                  idx === pageIndex
                    ? 'w-6 bg-brand'
                    : 'w-2 bg-border-soft hover:bg-ink-muted',
                )}
              />
            ))}
          </div>

          <div className="flex items-center justify-end gap-2">
            <Button
              variant="ghost"
              size="sm"
              data-testid="product-tour-skip-btn"
              onClick={onSkip}
            >
              跳过
            </Button>
            <Button
              variant="secondary"
              size="sm"
              data-testid="product-tour-prev-btn"
              disabled={isFirst}
              onClick={() => setPageIndex((prev) => Math.max(0, prev - 1))}
            >
              <ChevronLeft className="h-3.5 w-3.5" />
              <span>上一步</span>
            </Button>
            {isLast ? (
              <Button
                variant="primary"
                size="sm"
                data-testid="product-tour-finish-btn"
                onClick={onComplete}
              >
                完成导览
              </Button>
            ) : (
              <Button
                variant="primary"
                size="sm"
                data-testid="product-tour-next-btn"
                onClick={() =>
                  setPageIndex((prev) => Math.min(pages.length - 1, prev + 1))
                }
              >
                <span>下一步</span>
                <ChevronRight className="h-3.5 w-3.5" />
              </Button>
            )}
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
