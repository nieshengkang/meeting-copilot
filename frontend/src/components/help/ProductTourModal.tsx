import { useEffect, useState } from 'react';
import {
  BookOpen,
  ChevronLeft,
  ChevronRight,
  Mic,
  ShieldCheck,
  Sparkles,
  Users,
} from 'lucide-react';
import { Ling } from '../Ling';
import tourManifest from '../../assets/onboarding/tour-manifest.json';
import slide01Url from '../../assets/onboarding/01-welcome.svg';
import slide02Url from '../../assets/onboarding/02-workbench.svg';
import slide03Url from '../../assets/onboarding/03-knowledge-base.svg';
import slide04Url from '../../assets/onboarding/04-start-privacy.svg';
import slide05Url from '../../assets/onboarding/05-explain-ask.svg';
import slide06Url from '../../assets/onboarding/06-history-security.svg';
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

export const TOUR_IMAGE_MAP: Record<string, string> = {
  '01-welcome.svg': slide01Url,
  '02-workbench.svg': slide02Url,
  '03-knowledge-base.svg': slide03Url,
  '04-start-privacy.svg': slide04Url,
  '05-explain-ask.svg': slide05Url,
  '06-history-security.svg': slide06Url,
};

export const PRODUCT_TOUR_MANIFEST: TourManifestData = tourManifest as TourManifestData;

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

  const imageSrc = TOUR_IMAGE_MAP[currentPage.imageFile] ?? '';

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
        className="max-w-3xl gap-4 p-6"
      >
        <DialogHeader className="space-y-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <Ling pose="study" size={42} />
            <Badge variant="brand" size="sm" shape="pill">
              <Sparkles className="h-3 w-3" />
              <span>产品导览 · 第 {pageIndex + 1} / {pages.length} 页</span>
            </Badge>
            {appVersion ? (
              <Badge variant="default" size="sm" shape="pill" className="tabular-nums-strict">
                v{appVersion}
              </Badge>
            ) : null}
            {mode === 'manual' ? (
              <Badge variant="default" size="sm" shape="pill">
                帮助中心重看
              </Badge>
            ) : null}
          </div>
          <DialogTitle data-testid="product-tour-title" className="text-lg font-semibold text-ink-primary">
            {currentPage.title}
          </DialogTitle>
          <DialogDescription className="text-xs leading-relaxed text-ink-secondary">
            {currentPage.description}
          </DialogDescription>
        </DialogHeader>

        {/* Screen H Panel 1: Welcome Hero Feature Cards on Page 1; Annotated SVG Slides on Pages 2..6 */}
        {pageIndex === 0 ? (
          <div className="space-y-[14px]">
            <div className="grid grid-cols-1 gap-[12px] sm:grid-cols-2">
              <div className="rounded-[10px] border border-hairline bg-canvas p-[14px]">
                <div className="flex items-center gap-2 text-[13px] font-bold text-ink-primary">
                  <Mic className="h-4 w-4 text-brand dark:text-brand-hover" />
                  <span>无 Bot 本地双路采集</span>
                </div>
                <p className="mt-[6px] text-[12px] leading-[18px] text-ink-secondary">
                  Windows 原生声卡分离「他人」与「我」两路音频，零机器人入会，默认不留存原始录音。
                </p>
              </div>
              <div className="rounded-[10px] border border-hairline bg-canvas p-[14px]">
                <div className="flex items-center gap-2 text-[13px] font-bold text-ink-primary">
                  <Users className="h-4 w-4 text-brand dark:text-brand-hover" />
                  <span>豆包精修 + 本地声纹</span>
                </div>
                <p className="mt-[6px] text-[12px] leading-[18px] text-ink-secondary">
                  火山豆包二遍精修叠加 100 词动态热词，本地 CAM++ 自动区分多位远端发言人并支持跨会认人。
                </p>
              </div>
              <div className="rounded-[10px] border border-hairline bg-canvas p-[14px]">
                <div className="flex items-center gap-2 text-[13px] font-bold text-ink-primary">
                  <BookOpen className="h-4 w-4 text-brand dark:text-brand-hover" />
                  <span>本地知识库反幻觉解释</span>
                </div>
                <p className="mt-[6px] text-[12px] leading-[18px] text-ink-secondary">
                  支持 Word / Excel / PDF 等 7 类文档与大表切块；历史需求关系严格依据知识库并附可点击出处。
                </p>
              </div>
              <div className="rounded-[10px] border border-hairline bg-canvas p-[14px]">
                <div className="flex items-center gap-2 text-[13px] font-bold text-ink-primary">
                  <ShieldCheck className="h-4 w-4 text-brand dark:text-brand-hover" />
                  <span>防共享隐身悬浮窗</span>
                </div>
                <p className="mt-[6px] text-[12px] leading-[18px] text-ink-secondary">
                  默认开启系统级防共享隐身，支持极简贴边胶囊、原文就地展开、快问抽屉与 Alt+Shift+* 盲操。
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-center gap-x-[12px] gap-y-1.5 rounded-[10px] bg-callout px-[16px] py-[11px] text-[12px] font-medium text-brand dark:text-brand-hover">
              <span>① 会前导入 PRD / 表格</span>
              <span className="text-ink-muted">→</span>
              <span>② 会中隐身悬浮看人话解释</span>
              <span className="text-ink-muted">→</span>
              <span>③ 会后自动后台生纪要</span>
            </div>
          </div>
        ) : (
          <>
            {/* Visual Slide with Numbered Callout Pins */}
            <div className="relative overflow-hidden rounded-2xl border border-hairline bg-canvas shadow-card">
              <img
                src={imageSrc}
                alt={currentPage.alt}
                data-testid={`product-tour-image-${currentPage.id}`}
                className="block h-auto max-h-[300px] w-full object-contain"
              />
              {currentPage.callouts.map((pin) => (
                <span
                  key={pin.number}
                  aria-hidden="true"
                  style={{ left: `${pin.xPct}%`, top: `${pin.yPct}%` }}
                  className="pointer-events-none absolute -translate-x-1/2 -translate-y-1/2 inline-flex h-6 w-6 items-center justify-center rounded-full border-2 border-white bg-brand text-[11px] font-bold text-white shadow-popover"
                >
                  {pin.number}
                </span>
              ))}
            </div>

            {/* Numbered Callout Legend */}
            <ol className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
              {currentPage.callouts.map((pin) => (
                <li
                  key={pin.number}
                  className="flex items-start gap-2.5 rounded-xl border border-callout-border/80 bg-callout/55 p-3 text-xs"
                >
                  <span className="mt-0.5 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-brand text-[11px] font-bold text-white">
                    {pin.number}
                  </span>
                  <div className="min-w-0">
                    <div className="font-semibold text-ink-primary">{pin.label}</div>
                    <p className="mt-0.5 text-[11px] leading-snug text-ink-secondary">
                      {pin.detail}
                    </p>
                  </div>
                </li>
              ))}
            </ol>
          </>
        )}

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
