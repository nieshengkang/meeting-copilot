import { CircleHelp, GitCompare, Info, ListChecks, MessagesSquare, Sparkles, TriangleAlert } from 'lucide-react';
import type { MeetingSummaryDocument } from '../../types/contract';
import { MarkdownChunkRenderer } from '../kb/MarkdownChunkRenderer';
import { getSummaryTemplateOption } from './summaryHelpers';

function sectionIcon(name: string) {
  if (name === 'Action Items') return ListChecks;
  if (name === '会议信息') return Info;
  if (name === '需求变更点') return GitCompare;
  if (name === '待确认问题') return CircleHelp;
  if (name.includes('风险')) return TriangleAlert;
  if (/结论|决定/.test(name)) return Sparkles;
  return MessagesSquare;
}

/** Keep duplicate headings in source order. Never treat a fenced example as a template. */
export function summarySections(md: string) {
  const starts = [0];
  let fence = '';
  for (const line of md.matchAll(/^.*$/gm)) {
    const marker = /^ {0,3}(\x60{3,}|~{3,})(.*)$/.exec(line[0]);
    if (fence) {
      if (marker && marker[1].startsWith(fence) && !marker[2].trim()) fence = '';
    } else if (marker) {
      fence = marker[1];
    } else if (line.index && /^##[ \t]+\S/.test(line[0])) {
      starts.push(line.index);
    }
  }
  return starts.map((start, i) => {
    const markdown = md.slice(start, starts[i + 1]);
    const heading = /^##[ \t]+(.+)(?:\r?\n|$)/.exec(markdown);
    return { title: heading?.[1].trim() ?? '', body: markdown.slice(heading?.[0].length ?? 0), markdown };
  });
}

export function SummaryPaper({ summary, sections = summarySections(summary.content_md), onSection }: {
  summary: MeetingSummaryDocument;
  sections?: ReturnType<typeof summarySections>;
  onSection?: (index: number, el: HTMLElement | null) => void;
}) {
  const headings = getSummaryTemplateOption(summary.template_id)?.headings;
  const offset = sections[0]?.title ? 0 : 1;
  const standard = headings && sections.length === headings.length + offset &&
    headings.every((name, i) => sections[i + offset].title === (i + 1) + '. ' + name);
  return (
    <div className={standard ? 'ling-minutes' : 'space-y-4'}>
      {sections.map(({ markdown, body }, index) => {
        if (sections.length > 1 && !markdown.trim()) return null;
        const name = standard && headings[index - offset];
        const ref = (el: HTMLElement | null) => onSection?.(index, el);
        if (!name) return (
          <section key={index} ref={ref} className="scroll-mt-4">
            <MarkdownChunkRenderer content={markdown} className={standard ? 'ling-minutes-title' : 'space-y-4 text-sm leading-6'} />
          </section>
        );
        const Icon = sectionIcon(name);
        return (
          <section key={index} ref={ref} className={Icon === Sparkles ? 'ling-conclusion' : Icon === Info ? 'ling-chapter ling-source-info' : 'ling-chapter'}>
            <h3><Icon size={16} aria-hidden="true" />{name}</h3>
            {body.trim() && <MarkdownChunkRenderer content={body} className="min-w-0" />}
          </section>
        );
      })}
    </div>
  );
}
