import './citations.css';
import { ArrowUpRight, FileText } from 'lucide-react';
import { citationLabel } from '../../stores/meetingStoreHelpers';
import type { CitationItem } from '../../types/contract';

interface CitationListProps {
  citations: CitationItem[];
  text: string;
  livePolicy?: 'checked_v1';
  onSelect: (citation: CitationItem) => void;
  testIdPrefix: string;
  testId?: string;
  expandedChunkId?: string;
}

/** A retrieved chunk is only a candidate until its original number occurs in the protected text. */
export function CitationList({
  citations, text, livePolicy, onSelect, testIdPrefix, testId, expandedChunkId,
}: CitationListProps) {
  if (!citations.length) return null;
  return (
    <div data-testid={testId} className="ling-citations flex min-w-0 max-w-full flex-wrap gap-1.5">
      {citations.map((cit) => {
        const label = citationLabel(text, cit.citation_index, livePolicy);
        return (
          <button
            key={`${cit.chunk_id}-${cit.citation_index}`}
            type="button"
            data-testid={`${testIdPrefix}-${cit.chunk_id}`}
            aria-expanded={expandedChunkId === undefined ? undefined : expandedChunkId === cit.chunk_id}
            data-candidate={label === '检索候选'}
            title={`${label} [#${cit.citation_index}] ${cit.doc_name} ${cit.version} · ${cit.heading_path}\n${cit.snippet}`}
            onClick={(event) => { event.stopPropagation(); onSelect(cit); }}
            className="inline-flex min-w-0 max-w-full items-center gap-1.5 rounded-lg border border-hairline bg-subtle px-2.5 py-2 text-left text-xs leading-4 text-ink-secondary transition-colors hover:border-brand/40 hover:bg-brand-soft aria-expanded:bg-brand-soft"
          >
            <FileText className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span className={label === '检索候选' ? 'shrink-0' : 'shrink-0 font-medium text-brand'}>
              {label} [#{cit.citation_index}]
            </span>
            <span className="min-w-0 break-words">{cit.doc_name} · {cit.heading_path}{cit.version ? ` · ${cit.version}` : ''}</span>
            <ArrowUpRight size={14} className="ml-auto shrink-0" aria-hidden="true" />
          </button>
        );
      })}
    </div>
  );
}
