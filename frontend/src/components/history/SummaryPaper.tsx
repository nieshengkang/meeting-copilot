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

/** Keep all sections and source markers. Only known template headings get a special layout. */
export function SummaryPaper({ summary }: { summary: MeetingSummaryDocument }) {
  const md = summary.content_md;
  const template = getSummaryTemplateOption(summary.template_id);
  const parts = md.split(/^##[ \t]+(.+)$/gm);
  if (!template || parts.length !== template.sectionCount * 2 + 1 ||
      template.headings.some((h, i) => parts[2 * i + 1].trim() !== (i + 1) + '. ' + h) ||
      /^(?:~~~|\x60{3})/m.test(md)) {
    return <MarkdownChunkRenderer content={md} className="space-y-4 text-[14px] leading-6" />;
  }
  return (
    <div className="ling-minutes">
      {parts[0].trim() && <MarkdownChunkRenderer content={parts[0]} className="ling-minutes-title" />}
      {template.headings.map((name, index) => {
        const Icon = sectionIcon(name);
        const text = parts[2 * index + 2].trim();
        return (
          <section key={name} className={Icon === Sparkles ? 'ling-conclusion' : 'ling-chapter'}>
            <h3><Icon size={16} aria-hidden="true" />{name}</h3>
            {text && <MarkdownChunkRenderer content={text} className="min-w-0" />}
          </section>
        );
      })}
    </div>
  );
}
