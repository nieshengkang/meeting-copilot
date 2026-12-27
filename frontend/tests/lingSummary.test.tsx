import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { SummaryPaper, summarySections } from '../src/components/history/SummaryPaper';
import type { MeetingSummaryDocument } from '../src/types/contract';

const prd = [
  ['会议信息', '评审范围仅限秒杀'],
  ['议题列表', '确认秒杀订单付款时限'],
  ['核心结论', '本次试行 15 分钟'],
  ['需求变更点', '旧版为 30 分钟 [#2]，另一版为 20 分钟 [#3]'],
  ['待确认问题', '支付结果未知时如何处理'],
  ['Action Items', '[ ] 补齐支付状态说明'],
  ['风险与依赖', '支付通知可能延迟'],
];

const markdown = '# 订单评审\n\n' + prd.map(([name, body], i) =>
  '## ' + (i + 1) + '. ' + name + '\n- ' + body,
).join('\n\n');

function summary(content_md: string, template_id = 'prd_review'): MeetingSummaryDocument {
  return {
    meeting_id: 'mtg_ling', content_md, template_id, revision: 3,
    model: 'fixture', provider: 'fixture', is_mock: true, used_map_reduce: false,
    created_at: '2026-12-27T10:00:00Z', updated_at: '2026-12-27T11:00:00Z',
  };
}

describe('小聆纪要阅读视图', () => {
  it.each(['LF', 'CRLF'])('保留七段原文、章节顺序及实际引用编号（%s）', endings => {
    const md = endings === 'LF' ? markdown : markdown.replaceAll('\n', '\r\n');
    const { container } = render(<SummaryPaper summary={summary(md)} />);
    expect(screen.getByText('订单评审')).toBeInTheDocument();
    const headings = screen.getAllByRole('heading', { level: 3 });
    expect(headings.map(h => h.textContent)).toEqual(prd.map(([name]) => name));
    headings.forEach((heading, index) => {
      expect(heading.closest('section')).toHaveTextContent(prd[index][1]);
    });
    expect(container).not.toHaveTextContent('[#1]');
  });

  it.each([
    ['缺少章节', markdown.replace('## 2. 议题列表', ''), '确认秒杀订单付款时限'],
    ['手工添加章节', markdown + '\n\n## 会后补记\n仅用于回归测试', '仅用于回归测试'],
    ['自定义标题', markdown.replace('3. 核心结论', '需要重新确认的决定'), '需要重新确认的决定'],
    ['代码围栏', '~~~md\n' + markdown + '\n~~~', '~~~md'],
  ])('%s 时回退到完整 Markdown 阅读，不丢失后续原文', (_, md, expected) => {
    const { container } = render(<SummaryPaper summary={summary(md)} />);
    expect(screen.queryAllByRole('heading', { level: 3 })).toHaveLength(0);
    expect(container).toHaveTextContent(expected);
    expect(container).toHaveTextContent('支付通知可能延迟');
    expect(container).toHaveTextContent('30 分钟 [#2]');
  });

  it.each(['~~~', '\x60\x60\x60\x60'])('目录跳过 %s 围栏内的示例，保留前后同名章节及原始换行', fence => {
    const md = ['## 议题', fence + 'md', '## 示例', '  ' + fence, '## 议题', '确认时间'].join('\r\n');
    const sections = summarySections(md);
    expect(sections.map(section => section.title)).toEqual(['议题', '议题']);
    expect(sections.map(section => section.markdown).join('')).toBe(md);
  });

  it('模板标识未知、空正文或纯手写内容时不构造模板结论', () => {
    const { rerender, container } = render(<SummaryPaper summary={summary(markdown, 'future_template')} />);
    expect(container).toHaveTextContent('7. 风险与依赖');
    rerender(<SummaryPaper summary={summary('')} />);
    expect(container).toHaveTextContent('空内容');
    rerender(<SummaryPaper summary={summary('暂不下结论，等待补充材料。')} />);
    expect(container.textContent).toBe('暂不下结论，等待补充材料。');
  });
});
