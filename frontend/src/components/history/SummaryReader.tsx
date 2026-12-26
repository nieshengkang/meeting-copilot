import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRight, FileText } from 'lucide-react';
import { useConnectionStore } from '../../stores/connectionStore';
import type { CitationItem, KbDocumentPreviewResponse, MeetingSummaryDocument } from '../../types/contract';
import { DocumentPreviewDrawer } from '../kb/DocumentPreviewDrawer';
import { MarkdownChunkRenderer } from '../kb/MarkdownChunkRenderer';
import { cn } from '../ui';

export function HistorySources({ citations }: { citations: CitationItem[] }) {
  const api = useConnectionStore(s => s.apiClient);
  const [target, setTarget] = useState<CitationItem | null>(null);
  const [doc, setDoc] = useState<KbDocumentPreviewResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!target || !api) return;
    let cancelled = false;
    setDoc(null);
    setError(null);
    void api.getKbDocumentPreview(target.doc_id).then(data => {
      if (cancelled) return;
      if (!data.chunks.some(chunk => chunk.id === target.chunk_id)) {
        setError('文档已更新，无法定位当时的引用片段。');
        return;
      }
      setDoc(data);
    }).catch(err => {
      if (!cancelled) setError(err instanceof Error ? err.message : '无法加载引用片段');
    });
    return () => { cancelled = true; };
  }, [api, target]);
  return (
    <div className="mt-2 flex flex-wrap gap-3">
      {citations.map(cit => (
        <button key={`${cit.chunk_id}-${cit.citation_index}`} type="button"
          disabled={!api} onClick={() => setTarget(cit)}
          className="inline-flex items-center gap-1.5 break-all text-left text-[13px] text-brand hover:underline">
          <FileText className="shrink-0" size={15}/>{cit.doc_name}{cit.heading_path && ` · ${cit.heading_path}`}
        </button>
      ))}
      {target && <DocumentPreviewDrawer open data={doc} error={error} loading={!doc && !error}
        highlightChunkId={target.chunk_id} onClose={() => {setTarget(null); setDoc(null); setError(null);}}/>}
    </div>
  );
}

interface SummaryReaderProps {
  summary: MeetingSummaryDocument;
  onShowTranscript: () => void;
}

export function SummaryReader({summary, onShowTranscript}: SummaryReaderProps) {
  // Keep every section and the original order, including custom and unstructured Markdown.
  const sections = useMemo(() => summary.content_md.split(/(?=^##[ \t]+\S)/m).map(part => {
    const heading = /^##[ \t]+(.+)(?:\r?\n|$)/.exec(part);
    return { title:heading?.[1].trim() ?? '', body:part.slice(heading?.[0].length ?? 0) };
  }), [summary.content_md]);
  const [active,setActive] = useState(()=>sections.findIndex(s=>s.title));
  const refs = useRef<Array<HTMLElement | null>>([]);
  return (
    <div data-testid="history-summary-preview" className="grid w-full grid-cols-1 gap-8 xl:grid-cols-[minmax(0,1fr)_minmax(160px,19%)] 2xl:gap-12">
      <div className="min-w-0 space-y-[22px] break-words">
        {sections.map(({title,body},index)=>(
          <section key={index} ref={el=>{refs.current[index]=el;}} className="scroll-mt-4">
            {title && <h3 className="mb-2 text-[17px] font-semibold">{title}</h3>}
            {body.trim() && <MarkdownChunkRenderer content={body}
              className={cn('!text-[15px] !leading-[1.85] [&_table]:text-sm',
                /待确认|风险与依赖/.test(title) && 'rounded-lg bg-warning-soft px-4 py-2')}/>}
          </section>
        ))}
      </div>
      <aside className="sticky top-0 hidden max-h-[60vh] self-start overflow-auto break-words text-[13px] xl:block">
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
          <p>生成模型<br/><strong className="text-ink-secondary">{summary.provider} · {summary.model}</strong></p>
          <p>纪要由 AI 整理。涉及重要决策，请核对会议原话。</p>
          <button type="button" onClick={onShowTranscript} className="flex items-center gap-1.5 text-brand">
            查看完整转写 <ArrowRight size={14}/>
          </button>
        </div>
      </aside>
    </div>
  );
}
