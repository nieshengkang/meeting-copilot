import type { ReactNode } from 'react';
import type { KbTermItem } from '../../types/contract';
import { HighlightedTermText } from '../meeting/HighlightedTermText';

interface MarkdownBlock {
  type: 'heading' | 'table' | 'ul' | 'ol' | 'paragraph';
  level?: number;
  lines?: string[];
  headers?: string[];
  rows?: string[][];
}

function hasUnescapedPipe(line: string): boolean {
  for (let i = 0; i < line.length; i += 1) {
    if (line[i] === '\\' && line[i + 1] === '|') {
      i += 1;
      continue;
    }
    if (line[i] === '|') {
      return true;
    }
  }
  return false;
}

function splitTableRow(line: string): string[] {
  let s = line.trim();

  // Strip leading unescaped pipe
  if (s.startsWith('|')) {
    s = s.slice(1);
  }

  // Strip trailing unescaped pipe (an even number of preceding backslashes means unescaped)
  if (s.endsWith('|')) {
    let backslashes = 0;
    for (let j = s.length - 2; j >= 0 && s[j] === '\\'; j -= 1) {
      backslashes += 1;
    }
    if (backslashes % 2 === 0) {
      s = s.slice(0, -1);
    }
  }

  const cells: string[] = [];
  let current = '';
  for (let i = 0; i < s.length; i += 1) {
    if (s[i] === '\\' && s[i + 1] === '|') {
      current += '|';
      i += 1;
      continue;
    }
    if (s[i] === '|') {
      cells.push(current.trim());
      current = '';
      continue;
    }
    current += s[i];
  }
  cells.push(current.trim());
  return cells;
}

function isTableSeparator(line: string): boolean {
  const trimmed = line.trim();
  if (!hasUnescapedPipe(trimmed) || !trimmed.includes('-')) {
    return false;
  }
  const cells = splitTableRow(trimmed);
  return cells.length > 0 && cells.every((c) => /^:?-{2,}:?$/.test(c));
}

function parseMarkdownBlocks(content: string): MarkdownBlock[] {
  const rawLines = content.replace(/\r\n/g, '\n').split('\n');
  const blocks: MarkdownBlock[] = [];
  let i = 0;

  while (i < rawLines.length) {
    const line = rawLines[i];
    const trimmed = line.trim();

    if (trimmed.length === 0) {
      i += 1;
      continue;
    }

    // Heading (# .. ####)
    const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (headingMatch) {
      blocks.push({
        type: 'heading',
        level: headingMatch[1].length,
        lines: [headingMatch[2]],
      });
      i += 1;
      continue;
    }

    // Markdown table: header row + separator row
    if (
      hasUnescapedPipe(trimmed) &&
      i + 1 < rawLines.length &&
      isTableSeparator(rawLines[i + 1])
    ) {
      const headers = splitTableRow(trimmed);
      const rows: string[][] = [];
      i += 2;
      while (i < rawLines.length) {
        const rowLine = rawLines[i].trim();
        if (!rowLine || !hasUnescapedPipe(rowLine)) {
          break;
        }
        rows.push(splitTableRow(rowLine));
        i += 1;
      }
      blocks.push({ type: 'table', headers, rows });
      continue;
    }

    // Unordered list
    if (/^[-*+]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < rawLines.length && /^[-*+]\s+/.test(rawLines[i].trim())) {
        items.push(rawLines[i].trim().replace(/^[-*+]\s+/, ''));
        i += 1;
      }
      blocks.push({ type: 'ul', lines: items });
      continue;
    }

    // Ordered list
    if (/^\d+\.\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < rawLines.length && /^\d+\.\s+/.test(rawLines[i].trim())) {
        items.push(rawLines[i].trim().replace(/^\d+\.\s+/, ''));
        i += 1;
      }
      blocks.push({ type: 'ol', lines: items });
      continue;
    }

    // Paragraph (accumulate consecutive plain lines)
    const paraLines: string[] = [];
    while (i < rawLines.length) {
      const curr = rawLines[i].trim();
      if (
        !curr ||
        /^(#{1,4})\s+/.test(curr) ||
        /^[-*+]\s+/.test(curr) ||
        /^\d+\.\s+/.test(curr) ||
        (hasUnescapedPipe(curr) &&
          i + 1 < rawLines.length &&
          isTableSeparator(rawLines[i + 1]))
      ) {
        break;
      }
      paraLines.push(rawLines[i]);
      i += 1;
    }
    blocks.push({ type: 'paragraph', lines: paraLines });
  }

  return blocks;
}

function renderPlainSegment(
  segment: string,
  keyPrefix: string,
  highlightTerms?: readonly KbTermItem[],
): ReactNode {
  if (!highlightTerms || highlightTerms.length === 0) {
    return segment;
  }
  return (
    <HighlightedTermText
      key={keyPrefix}
      text={segment}
      activeTerms={highlightTerms}
    />
  );
}

function renderInlineMarkdown(
  text: string,
  highlightTerms?: readonly KbTermItem[],
): ReactNode[] {
  const parts: ReactNode[] = [];
  const tokenRe = /(\*\*[^*]+\*\*|`[^`]+`)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let keyIdx = 0;

  while ((match = tokenRe.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parts.push(
        renderPlainSegment(
          text.slice(lastIndex, match.index),
          `p-${keyIdx}`,
          highlightTerms,
        ),
      );
      keyIdx += 1;
    }
    const token = match[0];
    if (token.startsWith('**') && token.endsWith('**')) {
      parts.push(
        <strong key={`b-${keyIdx}`} className="font-semibold text-ink-primary">
          {renderPlainSegment(token.slice(2, -2), `bi-${keyIdx}`, highlightTerms)}
        </strong>,
      );
    } else if (token.startsWith('`') && token.endsWith('`')) {
      parts.push(
        <code
          key={`c-${keyIdx}`}
          className="rounded bg-subtle px-1 py-0.5 font-mono text-[12px] text-brand dark:text-brand-hover"
        >
          {token.slice(1, -1)}
        </code>,
      );
    }
    keyIdx += 1;
    lastIndex = tokenRe.lastIndex;
  }

  if (lastIndex < text.length) {
    parts.push(
      renderPlainSegment(text.slice(lastIndex), `tail-${keyIdx}`, highlightTerms),
    );
  }

  return parts.length > 0
    ? parts
    : [renderPlainSegment(text, 'single', highlightTerms)];
}

export interface MarkdownChunkRendererProps {
  content: string;
  className?: string;
  highlightTerms?: readonly KbTermItem[];
}

/**
 * Lightweight, XSS-safe Markdown renderer tailored for PRD chunks:
 * preserves headings, lists, bold/code inline spans, and renders Markdown tables cleanly.
 */
export function MarkdownChunkRenderer({
  content,
  className = '',
  highlightTerms,
}: MarkdownChunkRendererProps) {
  const blocks = parseMarkdownBlocks(content);

  if (blocks.length === 0) {
    return <p className={`text-xs italic text-ink-muted ${className}`}>（空内容）</p>;
  }

  return (
    <div className={`space-y-2.5 text-sm leading-relaxed text-ink-secondary ${className}`}>
      {blocks.map((block, idx) => {
        if (block.type === 'heading') {
          const text = block.lines?.[0] ?? '';
          const level = block.level ?? 2;
          const sizeClass =
            level === 1
              ? 'text-base font-bold text-ink-primary'
              : level === 2
                ? 'text-sm font-bold text-ink-primary'
                : 'text-sm font-semibold text-ink-primary';
          return (
            <div key={idx} className={sizeClass}>
              {renderInlineMarkdown(text, highlightTerms)}
            </div>
          );
        }

        if (block.type === 'table' && block.headers) {
          return (
            <div
              key={idx}
              className="overflow-x-auto rounded-[6px] border border-hairline bg-surface"
            >
              <table className="min-w-full divide-y divide-hairline text-left text-[11.5px] leading-[17px]">
                <thead className="bg-canvas">
                  <tr>
                    {block.headers.map((h, colIdx) => (
                      <th
                        key={colIdx}
                        className="whitespace-nowrap px-[10px] py-[7px] font-semibold text-ink-primary"
                      >
                        {renderInlineMarkdown(h, highlightTerms)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-hairline/70">
                  {(block.rows ?? []).map((row, rowIdx) => (
                    <tr key={rowIdx} className="hover:bg-subtle/40">
                      {block.headers!.map((_, colIdx) => (
                        <td
                          key={colIdx}
                          className="px-[10px] py-[7px] align-top text-ink-secondary"
                        >
                          {renderInlineMarkdown(row[colIdx] ?? '', highlightTerms)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }

        if (block.type === 'ul') {
          return (
            <ul key={idx} className="list-disc space-y-1 pl-5">
              {(block.lines ?? []).map((item, liIdx) => (
                <li key={liIdx}>{renderInlineMarkdown(item, highlightTerms)}</li>
              ))}
            </ul>
          );
        }

        if (block.type === 'ol') {
          return (
            <ol key={idx} className="list-decimal space-y-1 pl-5">
              {(block.lines ?? []).map((item, liIdx) => (
                <li key={liIdx}>{renderInlineMarkdown(item, highlightTerms)}</li>
              ))}
            </ol>
          );
        }

        return (
          <p key={idx} className="whitespace-pre-wrap break-words">
            {renderInlineMarkdown((block.lines ?? []).join('\n'), highlightTerms)}
          </p>
        );
      })}
    </div>
  );
}
