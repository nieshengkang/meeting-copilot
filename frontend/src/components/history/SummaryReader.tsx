import { useMemo, useRef, useState } from 'react';
import { ArrowRight } from 'lucide-react';
import type { MeetingSummaryDocument } from '../../types/contract';
import { SummaryPaper, summarySections } from './SummaryPaper';
import { cn } from '../ui';

interface SummaryReaderProps {
  summary: MeetingSummaryDocument;
  onShowTranscript: () => void;
}

export function SummaryReader({summary, onShowTranscript}: SummaryReaderProps) {
  const sections = useMemo(() => summarySections(summary.content_md), [summary.content_md]);
  const [active,setActive] = useState(()=>sections.findIndex(s=>s.title));
  const refs = useRef<Array<HTMLElement | null>>([]);
  return (
    <div data-testid="history-summary-preview" className="ling-summary-reader">
      <div className="min-w-0 break-words">
        <SummaryPaper summary={summary} sections={sections} onSection={(index, el) => { refs.current[index] = el; }} />
      </div>
      <aside className="self-start break-words text-[13px]">
        {sections.some(s=>s.title) && <nav aria-label="纪要目录" className="mb-5 border-b border-hairline pb-5">
          <h4 className="mb-3 font-semibold">纪要目录</h4>
          {sections.map(({title},index)=>title && (
            <button key={index} type="button" aria-current={index===active?'location':undefined}
              className={cn('block w-full border-l-2 py-1.5 pl-3 text-left hover:text-brand',
                index===active?'border-brand font-semibold text-brand':'border-hairline text-ink-secondary')}
              onClick={()=>{setActive(index); refs.current[index]?.scrollIntoView?.({block:'start'});}}>
              {title}
            </button>
          ))}
        </nav>}
        <div className="space-y-3 text-xs leading-relaxed text-ink-muted">
          <p className="ling-reader-model">生成模型<br/><strong className="text-ink-secondary">{summary.provider} · {summary.model}</strong></p>
          <p>纪要由 AI 整理。涉及重要决策，请核对会议原话。</p>
          <button type="button" onClick={onShowTranscript} className="flex items-center gap-1.5 text-brand">
            查看完整转写 <ArrowRight size={14}/>
          </button>
        </div>
      </aside>
    </div>
  );
}
