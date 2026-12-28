import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { formatUsageWindow } from '../src/components/usage/usageFormatters';
import { SummaryReader } from '../src/components/history/SummaryReader';
import { DailyUsageTrendCard } from '../src/components/usage/DailyUsageTrendCard';
import { ProviderCostShareGaugeCard } from '../src/components/usage/ProviderCostBreakdownCard';
import type { UsageByProviderResponse, UsageDailyResponse } from '../src/types/contract';

describe('历史和用量工作区', () => {
  it('按服务返回的时区还原自然日，排除次日零点', () => {
    expect(formatUsageWindow('2026-11-30T16:00:00Z','2026-12-27T16:00:00Z',480)).toBe('12/1 – 12/27');
    expect(formatUsageWindow('2026-12-01T08:00:00Z','2026-12-02T08:00:00Z',-480)).toBe('12/1 – 12/1');
    expect(formatUsageWindow('bad','bad',0)).toBeNull();
  });

  it('保留模板外的段落、原始顺序和重复标题，目录与转写入口可用', () => {
    const onShowTranscript = vi.fn();
    render(<SummaryReader summary={{
      meeting_id: 'history-reading', template_id: 'prd_review', revision: 2, provider: 'mock',
      model: 'mock', is_mock: true, used_map_reduce: false, created_at: '', updated_at: '',
      content_md: '手工补注\n## 议题列表\n- A 方案\n## 核心结论\n未决\n## 风险与依赖\n旧接口\n## 风险与依赖\n新接口',
    }} onShowTranscript={onShowTranscript} />);
    const reader = screen.getByTestId('history-summary-preview');
    expect(reader.textContent).toMatch(/手工补注.*A 方案.*未决.*旧接口.*新接口/);
    const toc = screen.getByRole('navigation', { name: '纪要目录' });
    const second = within(toc).getAllByRole('button', { name: '风险与依赖' })[1];
    fireEvent.click(second);
    expect(second).toHaveAttribute('aria-current', 'location');
    fireEvent.click(screen.getByRole('button', { name: '查看完整转写' }));
    expect(onShowTranscript).toHaveBeenCalledOnce();
  });

  it('本月只有一天数据时费用柱高有效，键盘焦点能查看并收起明细', () => {
    const data: UsageDailyResponse = {
      window: { range: 'month', from: '2026-12-01', to: '2026-12-01', tz_offset_minutes: 480 },
      days: [{ date: '2026-12-01', asr_audio_s: 36, estimated_cost_cny: 0.01,
        llm_input_tokens: 1, llm_output_tokens: 1, embedding_tokens: 0, has_mock_usage: false }],
    };
    render(<DailyUsageTrendCard data={data} range="month" tzLabel="UTC+8"
      loading={false} error={null} onRetry={vi.fn()} onRangeChange={vi.fn()}/>);
    expect(screen.getByTestId('usage-cost-area').innerHTML).not.toMatch(/NaN|Infinity/);
    const point = screen.getByTestId('usage-daily-bar-2026-12-01');
    fireEvent.focus(point);
    expect(screen.getByRole('tooltip')).toHaveTextContent('¥ 0.01');
    fireEvent.keyDown(point, { key: 'Escape' });
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId('usage-daily-metric-llm'));
    expect(screen.queryByTestId('usage-cost-area')).not.toBeInTheDocument();
    expect(point).toHaveAttribute('aria-label', '2026-12-01 2');
  });

  it('费用占比按实际服务商聚合同厂多个模型，演示记录不产生分区', () => {
    const data: UsageByProviderResponse = {
      window: { range: '30d', from: '2026-11-01', to: '2026-12-01', tz_offset_minutes: 480 },
      pricing_updated_at: '2026-12-11',
      items: ['qwen-plus', 'qwen-turbo', 'mock'].map((model, index) => ({
        provider: ['qwen','dashscope','mock'][index], model, kind: 'llm', is_mock: index === 2,
        record_count: 1, audio_s: 0, input_tokens: 1000, output_tokens: 200,
        estimated_cost_cny: index === 2 ? 0 : 0.1,
        unit_price_ref: { basis: 'generic', label: '通用', unit: '1k_tokens', cny_per_unit: null,
          input_cny_per_1k: null, output_cny_per_1k: null, updated_at: '2026-12-11' },
      })),
      total: { record_count: 3, asr_duration_s: 0, llm_input_tokens: 3000, llm_output_tokens: 600,
        embedding_tokens: 0, estimated_cost_cny: 0.2, has_mock_usage: true },
    };
    render(<ProviderCostShareGaugeCard data={data} range="30d" loading={false} />);
    expect(screen.getByRole('img', { name: '服务类型费用构成' })).toHaveTextContent('¥ 0.20');
    expect(screen.getByRole('listitem')).toHaveTextContent('大模型100.0%');
    fireEvent.click(screen.getByRole('button', { name: '按服务商显示费用占比' }));
    const chart = screen.getByRole('img', { name: '服务商费用构成' });
    expect(chart.querySelectorAll('circle')).toHaveLength(1);
    expect(chart).toHaveTextContent('¥ 0.20');
    expect(screen.getByRole('listitem')).toHaveTextContent('100.0% · 2 个模型');
  });
});
