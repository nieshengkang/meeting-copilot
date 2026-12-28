import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { LingToaster } from '../src/components/LingToaster';
import { bookmarkNotice, summaryNotice } from '../src/utils/feedback';

describe('小聆消息提示', () => {
  it('省略空标题和默认标题，保留真实会议名称', () => {
    expect(summaryNotice('   ')).toBe('会议纪要已生成');
    expect(summaryNotice(' 未命名会议 ')).toBe('会议纪要已生成');
    expect(summaryNotice('会'.repeat(30))).toBe('「' + '会'.repeat(27) + '…」纪要已生成');
    expect(summaryNotice('需求评审')).toBe('「需求评审」纪要已生成');
  });

  it('使用同一套标疑提示', () => {
    expect(bookmarkNotice(true)).toBe('已标记为没听懂');
    expect(bookmarkNotice(false)).toBe('已取消标疑');
  });

  it('保留消息读屏区域', () => {
    render(<LingToaster />);
    expect(screen.getByRole('region', { name: /消息提示/ })).toHaveAttribute('aria-live', 'polite');
  });
});
