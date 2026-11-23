import { useState } from 'react';
import type { KbTermItem } from '../../types/contract';

export interface TermTextSegment {
  type: 'text' | 'term';
  value: string;
  termItem?: KbTermItem;
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/**
 * Splits plain text into non-overlapping React-safe segments matching active glossary terms.
 * Longest terms match first; matching is case-insensitive. Never uses HTML injection.
 */
export function splitTextByTerms(
  text: string,
  activeTerms: readonly KbTermItem[],
): TermTextSegment[] {
  if (!text || activeTerms.length === 0) {
    return text ? [{ type: 'text', value: text }] : [];
  }

  const normalizedMap = new Map<string, KbTermItem>();
  const validTerms: KbTermItem[] = [];
  for (const item of activeTerms) {
    const cleaned = item.term?.trim();
    if (!cleaned) {
      continue;
    }
    const key = cleaned.toLowerCase();
    if (!normalizedMap.has(key)) {
      normalizedMap.set(key, item);
      validTerms.push({ ...item, term: cleaned });
    }
  }

  if (validTerms.length === 0) {
    return [{ type: 'text', value: text }];
  }

  // Longest term first to avoid partial prefix shadowing (e.g., "滚动12个月" before "12个月")
  validTerms.sort((a, b) => b.term.length - a.term.length);
  const pattern = new RegExp(
    `(${validTerms.map((item) => escapeRegExp(item.term)).join('|')})`,
    'gi',
  );

  const segments: TermTextSegment[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = pattern.exec(text)) !== null) {
    const matchedText = match[0];
    if (matchedText.length === 0) {
      pattern.lastIndex += 1;
      continue;
    }
    if (match.index > lastIndex) {
      segments.push({
        type: 'text',
        value: text.slice(lastIndex, match.index),
      });
    }
    const foundTerm = normalizedMap.get(matchedText.toLowerCase());
    if (foundTerm) {
      segments.push({
        type: 'term',
        value: matchedText,
        termItem: foundTerm,
      });
    } else {
      segments.push({
        type: 'text',
        value: matchedText,
      });
    }
    lastIndex = pattern.lastIndex;
  }

  if (lastIndex < text.length) {
    segments.push({
      type: 'text',
      value: text.slice(lastIndex),
    });
  }

  return segments;
}

interface TermHighlightBadgeProps {
  matchedText: string;
  termItem: KbTermItem;
}

function TermHighlightBadge({ matchedText, termItem }: TermHighlightBadgeProps) {
  const [open, setOpen] = useState(false);

  const sourceLabel = termItem.source_doc_name
    ? termItem.source_heading_path
      ? `${termItem.source_doc_name} › ${termItem.source_heading_path}`
      : termItem.source_doc_name
    : null;

  return (
    <span
      className="relative inline-block"
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
    >
      <span
        role="button"
        tabIndex={0}
        data-testid={`term-highlight-${termItem.id}`}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onKeyDown={(e) => {
          if (e.key === 'Escape' && open) {
            e.preventDefault();
            e.stopPropagation();
            setOpen(false);
          } else if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            setOpen((prev) => !prev);
          }
        }}
        className="cursor-help rounded bg-brand-soft px-1 py-0.5 font-medium text-brand underline decoration-brand/45 decoration-dashed underline-offset-2 transition-colors hover:bg-brand/15 focus:outline-none focus:ring-2 focus:ring-brand/35 dark:text-brand-hover"
      >
        {matchedText}
      </span>

      {open ? (
        <span
          role="tooltip"
          data-testid={`term-tooltip-${termItem.id}`}
          className="absolute bottom-full left-0 z-30 mb-1.5 w-64 rounded-lg border border-hairline bg-[#1F2329] p-2.5 text-left text-xs font-normal leading-relaxed text-white shadow-popover dark:bg-subtle dark:text-ink-primary"
        >
          <span className="block font-semibold text-brand-hover">{termItem.term}</span>
          <span className="mt-1 block whitespace-pre-wrap text-white/95 dark:text-ink-primary">
            {termItem.definition}
          </span>
          {sourceLabel ? (
            <span className="mt-1.5 block border-t border-white/15 pt-1 text-[10px] text-white/70 dark:border-hairline dark:text-ink-muted">
              📎 出处：{sourceLabel}
            </span>
          ) : null}
        </span>
      ) : null}
    </span>
  );
}

export interface HighlightedTermTextProps {
  text: string;
  activeTerms?: readonly KbTermItem[];
}

export function HighlightedTermText({
  text,
  activeTerms = [],
}: HighlightedTermTextProps) {
  if (!text) {
    return null;
  }
  if (!activeTerms || activeTerms.length === 0) {
    return <>{text}</>;
  }

  const segments = splitTextByTerms(text, activeTerms);
  return (
    <>
      {segments.map((seg, idx) =>
        seg.type === 'term' && seg.termItem ? (
          <TermHighlightBadge
            key={`${seg.termItem.id}-${idx}`}
            matchedText={seg.value}
            termItem={seg.termItem}
          />
        ) : (
          <span key={`txt-${idx}`}>{seg.value}</span>
        ),
      )}
    </>
  );
}
