import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { UsageOverviewPage } from '../src/pages/UsageOverviewPage';
import { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import {
  DEFAULT_APP_SETTINGS,
  type UsageByProviderResponse,
  type UsageDailyResponse,
  type UsageSummaryResponse,
} from '../src/types/contract';

function jsonRes(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const SAMPLE_SUMMARY: UsageSummaryResponse = {
  meeting: null,
  total: {
    meeting_count: 18,
    asr_duration_s: 59760,
    llm_input_tokens: 581200,
    llm_output_tokens: 195400,
    embedding_tokens: 124800,
    estimated_cost_cny: 18.38,
    has_mock_usage: false,
  },
};

const SAMPLE_BY_PROVIDER: UsageByProviderResponse = {
  window: {
    range: '30d',
    from: '2026-11-06T16:00:00Z',
    to: '2026-12-06T16:00:00Z',
    tz_offset_minutes: 480,
  },
  pricing_updated_at: '2026-12-06',
  items: [
    {
      kind: 'asr',
      provider: 'volcengine',
      model: 'seedasr_twopass',
      is_mock: false,
      record_count: 24,
      audio_s: 51960,
      input_tokens: 0,
      output_tokens: 0,
      estimated_cost_cny: 14.43,
      unit_price_ref: {
        basis: 'provider_table',
        label: '¥1.00 / 小时',
        unit: 'hour',
        cny_per_unit: 1.0,
        input_cny_per_1k: null,
        output_cny_per_1k: null,
        updated_at: '2026-12-06',
      },
    },
    {
      kind: 'asr',
      provider: 'dashscope',
      model: 'paraformer-realtime-v2',
      is_mock: false,
      record_count: 4,
      audio_s: 7800,
      input_tokens: 0,
      output_tokens: 0,
      estimated_cost_cny: 1.86,
      unit_price_ref: {
        basis: 'provider_table',
        label: '¥0.86 / 小时',
        unit: 'hour',
        cny_per_unit: 0.86,
        input_cny_per_1k: null,
        output_cny_per_1k: null,
        updated_at: '2026-12-06',
      },
    },
    {
      kind: 'llm',
      provider: 'openai_compat',
      model: 'deepseek-chat',
      is_mock: false,
      record_count: 14,
      audio_s: 0,
      input_tokens: 62000,
      output_tokens: 30400,
      estimated_cost_cny: 0.25,
      unit_price_ref: {
        basis: 'generic',
        label: '入 ¥0.002 / 出 ¥0.006',
        unit: '1k_tokens',
        cny_per_unit: null,
        input_cny_per_1k: 0.002,
        output_cny_per_1k: 0.006,
        updated_at: '2026-12-06',
      },
    },
  ],
  total: {
    record_count: 42,
    asr_duration_s: 59760,
    llm_input_tokens: 62000,
    llm_output_tokens: 30400,
    embedding_tokens: 0,
    estimated_cost_cny: 16.54,
    has_mock_usage: false,
  },
};

const SAMPLE_DAILY: UsageDailyResponse = {
  window: {
    range: '7d',
    from: '2026-11-29T16:00:00Z',
    to: '2026-12-06T16:00:00Z',
    tz_offset_minutes: 480,
  },
  days: [
    {
      date: '2026-11-30',
      asr_audio_s: 3600,
      llm_input_tokens: 10000,
      llm_output_tokens: 4000,
      embedding_tokens: 0,
      estimated_cost_cny: 2.15,
      has_mock_usage: false,
    },
    {
      date: '2026-12-01',
      asr_audio_s: 5400,
      llm_input_tokens: 18000,
      llm_output_tokens: 6000,
      embedding_tokens: 1000,
      estimated_cost_cny: 3.1,
      has_mock_usage: false,
    },
    {
      date: '2026-12-02',
      asr_audio_s: 0,
      llm_input_tokens: 0,
      llm_output_tokens: 0,
      embedding_tokens: 0,
      estimated_cost_cny: 0,
      has_mock_usage: false,
    },
    {
      date: '2026-12-03',
      asr_audio_s: 2400,
      llm_input_tokens: 8000,
      llm_output_tokens: 2000,
      embedding_tokens: 0,
      estimated_cost_cny: 1.88,
      has_mock_usage: false,
    },
    {
      date: '2026-12-04',
      asr_audio_s: 9360,
      llm_input_tokens: 90000,
      llm_output_tokens: 38400,
      embedding_tokens: 18200,
      estimated_cost_cny: 3.42,
      has_mock_usage: false,
    },
    {
      date: '2026-12-05',
      asr_audio_s: 4800,
      llm_input_tokens: 22000,
      llm_output_tokens: 9000,
      embedding_tokens: 0,
      estimated_cost_cny: 2.94,
      has_mock_usage: false,
    },
    {
      date: '2026-12-06',
      asr_audio_s: 1800,
      llm_input_tokens: 9000,
      llm_output_tokens: 3000,
      embedding_tokens: 0,
      estimated_cost_cny: 1.65,
      has_mock_usage: false,
    },
  ],
};

describe('Wave 14 Usage Insights UI (Screen L & Screen M)', () => {
  beforeEach(() => {
    localStorage.clear();
    useSettingsStore.getState().reset();
    useMeetingStore.getState().reset();
    useSettingsStore.setState({
      settings: {
        ...DEFAULT_APP_SETTINGS,
        asr: {
          ...DEFAULT_APP_SETTINGS.asr,
          provider: 'volcengine',
          engine: 'seedasr_twopass',
        },
      },
      hasLoadedSettings: true,
    });
    useConnectionStore.setState({
      bridgeAvailable: false,
      wsState: 'connected',
      apiClient: null,
      serverStatus: null,
      appStatus: null,
      connection: null,
      lastWsError: null,
    });
  });

  it('renders real daily trend chart with zero-filled days, metric/range switchers, and provider breakdown with historical switch tags', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/v1/usage/summary')) {
        return jsonRes(SAMPLE_SUMMARY);
      }
      if (url.includes('/api/v1/usage/by-provider')) {
        return jsonRes(SAMPLE_BY_PROVIDER);
      }
      if (url.includes('/api/v1/usage/daily')) {
        return jsonRes(SAMPLE_DAILY);
      }
      return jsonRes({});
    });

    useConnectionStore.setState({
      apiClient: new LocalCoreApiClient({
        baseUrl: 'http://127.0.0.1:54321',
        token: 't'.repeat(64),
        fetchFn: fetchMock,
      }),
    });

    render(<UsageOverviewPage />);

    // Daily trend chart renders real bars & marks 2026-12-02 as zero-filled
    expect(await screen.findByTestId('usage-daily-chart')).toBeInTheDocument();
    expect(screen.getByTestId('usage-daily-bar-2026-12-02')).toHaveAttribute('data-zero', 'true');
    expect(screen.getByTestId('usage-daily-bar-2026-12-04')).toHaveAttribute('data-zero', 'false');

    // No static banner at rest; hovering peak bar reveals compact floating popover card (1:1 Figma Screen L)
    expect(screen.queryByTestId('usage-daily-hover-tooltip')).toBeNull();
    fireEvent.mouseEnter(screen.getByTestId('usage-daily-bar-2026-12-04'));
    const tooltip = screen.getByTestId('usage-daily-hover-tooltip');
    expect(tooltip).toHaveTextContent('2026-12-04（峰值）');
    expect(tooltip).toHaveTextContent('¥ 3.42');
    expect(tooltip).toHaveTextContent('ASR 2h 36m · LLM 128.4K');
    expect(tooltip).toHaveTextContent('向量 18.2K · 不含 Mock');
    fireEvent.mouseLeave(screen.getByTestId('usage-daily-chart'));
    expect(screen.queryByTestId('usage-daily-hover-tooltip')).toBeNull();

    // Switch metric to ASR duration
    fireEvent.click(screen.getByTestId('usage-daily-metric-asr'));
    expect(screen.getByTestId('usage-daily-bar-2026-12-04')).toHaveAttribute(
      'aria-label',
      '2026-12-04 156m',
    );

    // Provider breakdown renders historical switch tag & basis badges + footer pricing date
    expect(screen.getByTestId('usage-provider-row-asr-volcengine')).toHaveTextContent('¥ 14.43');
    expect(screen.getByTestId('usage-provider-row-asr-dashscope')).toHaveTextContent('历史切换');
    expect(screen.getAllByTestId('usage-basis-badge-provider_table')).toHaveLength(2);
    expect(screen.getByTestId('usage-basis-badge-generic')).toHaveTextContent('通用回退');
    expect(screen.getByTestId('usage-pricing-footer-note')).toHaveTextContent('2026-12-06');

    // Switch daily range to 30d & provider range to all -> issues corresponding API calls
    fireEvent.click(screen.getByTestId('usage-daily-range-30d'));
    fireEvent.click(screen.getByTestId('usage-provider-range-all'));

    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some((c) => String(c[0]).includes('/api/v1/usage/daily?range=30d')),
      ).toBe(true);
      expect(
        fetchMock.mock.calls.some((c) =>
          String(c[0]).includes('/api/v1/usage/by-provider?range=all'),
        ),
      ).toBe(true);
    });
  });

  it('renders Anti-Fake honest empty states (no placeholder bars) and error retry states when APIs fail', async () => {
    const emptyDaily: UsageDailyResponse = {
      window: SAMPLE_DAILY.window,
      days: SAMPLE_DAILY.days.map((d) => ({
        ...d,
        asr_audio_s: 0,
        llm_input_tokens: 0,
        llm_output_tokens: 0,
        embedding_tokens: 0,
        estimated_cost_cny: 0,
      })),
    };
    const emptyProvider: UsageByProviderResponse = {
      ...SAMPLE_BY_PROVIDER,
      items: [],
      total: {
        record_count: 0,
        asr_duration_s: 0,
        llm_input_tokens: 0,
        llm_output_tokens: 0,
        embedding_tokens: 0,
        estimated_cost_cny: 0,
        has_mock_usage: false,
      },
    };

    const emptyFetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/v1/usage/summary')) return jsonRes(SAMPLE_SUMMARY);
      if (url.includes('/api/v1/usage/by-provider')) return jsonRes(emptyProvider);
      if (url.includes('/api/v1/usage/daily')) return jsonRes(emptyDaily);
      return jsonRes({});
    });

    useConnectionStore.setState({
      apiClient: new LocalCoreApiClient({
        baseUrl: 'http://127.0.0.1:54321',
        token: 't'.repeat(64),
        fetchFn: emptyFetch,
      }),
    });

    const { unmount } = render(<UsageOverviewPage />);
    expect(await screen.findByTestId('usage-daily-empty')).toBeInTheDocument();
    expect(screen.queryByTestId('usage-daily-chart')).toBeNull();
    expect(screen.getByTestId('usage-provider-empty')).toBeInTheDocument();
    unmount();

    // Now test error + retry
    let failCount = 0;
    const errorFetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/v1/usage/summary')) return jsonRes(SAMPLE_SUMMARY);
      if (url.includes('/api/v1/usage/daily')) {
        failCount += 1;
        if (failCount === 1) {
          return jsonRes({ error: { code: 'INTERNAL_ERROR', message: 'daily offline' } }, 500);
        }
        return jsonRes(SAMPLE_DAILY);
      }
      if (url.includes('/api/v1/usage/by-provider')) {
        return jsonRes({ error: { code: 'INTERNAL_ERROR', message: 'provider offline' } }, 500);
      }
      return jsonRes({});
    });

    useConnectionStore.setState({
      apiClient: new LocalCoreApiClient({
        baseUrl: 'http://127.0.0.1:54321',
        token: 't'.repeat(64),
        fetchFn: errorFetch,
      }),
    });

    render(<UsageOverviewPage />);
    expect(await screen.findByTestId('usage-daily-error')).toBeInTheDocument();
    expect(screen.getByTestId('usage-provider-error')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('usage-daily-retry-btn'));
    expect(await screen.findByTestId('usage-daily-chart')).toBeInTheDocument();
  });

  it('isolates DEV mock toggle (hidden fail-closed in production, functional in development)', async () => {
    const mockProvider: UsageByProviderResponse = {
      ...SAMPLE_BY_PROVIDER,
      items: [
        ...SAMPLE_BY_PROVIDER.items,
        {
          kind: 'asr',
          provider: 'mock',
          model: 'mock-asr',
          is_mock: true,
          record_count: 6,
          audio_s: 750,
          input_tokens: 0,
          output_tokens: 0,
          estimated_cost_cny: 0,
          unit_price_ref: {
            basis: 'mock',
            label: '¥0.00（演示模式）',
            unit: 'mock',
            cny_per_unit: 0,
            input_cny_per_1k: null,
            output_cny_per_1k: null,
            updated_at: '2026-12-06',
          },
        },
      ],
      total: { ...SAMPLE_BY_PROVIDER.total, has_mock_usage: true },
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/v1/usage/summary')) return jsonRes(SAMPLE_SUMMARY);
      if (url.includes('/api/v1/usage/by-provider')) {
        return jsonRes(url.includes('include_mock=true') ? mockProvider : SAMPLE_BY_PROVIDER);
      }
      if (url.includes('/api/v1/usage/daily')) return jsonRes(SAMPLE_DAILY);
      return jsonRes({});
    });

    const apiClient = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:54321',
      token: 't'.repeat(64),
      fetchFn: fetchMock,
    });

    // 1. Production profile -> DEV mock toggle MUST be hidden
    useConnectionStore.setState({
      apiClient,
      connection: {
        baseUrl: 'http://127.0.0.1:54321',
        wsUrl: 'ws://127.0.0.1:54321/ws/session',
        token: 't'.repeat(64),
        mode: 'managed',
        state: 'ready',
        version: '1.8.0',
        error: null,
        runtimeProfile: 'production',
      },
    });
    const { unmount } = render(<UsageOverviewPage />);
    expect(await screen.findByTestId('usage-provider-row-asr-volcengine')).toBeInTheDocument();
    expect(screen.queryByTestId('usage-include-mock-switch')).toBeNull();
    unmount();

    // 2. Development profile -> toggle visible & queries include_mock=true
    useConnectionStore.setState({
      apiClient,
      connection: {
        baseUrl: 'http://127.0.0.1:54321',
        wsUrl: 'ws://127.0.0.1:54321/ws/session',
        token: 't'.repeat(64),
        mode: 'managed',
        state: 'ready',
        version: '1.8.0',
        error: null,
        runtimeProfile: 'development',
      },
    });
    render(<UsageOverviewPage />);
    const toggle = await screen.findByTestId('usage-include-mock-switch');
    fireEvent.click(toggle);

    expect(await screen.findByTestId('usage-provider-row-asr-mock')).toHaveTextContent('¥ 0.00');
    expect(screen.getByTestId('usage-basis-badge-mock')).toHaveTextContent('演示 Mock');
  });

  it('keeps 30-day dense chart contained (separate sparse X-axis, zero per-bar text overflow) and formats qwen as DashScope', async () => {
    const days30: UsageDailyResponse = {
      window: {
        range: '30d',
        from: '2026-11-06T16:00:00Z',
        to: '2026-12-06T16:00:00Z',
        tz_offset_minutes: 480,
      },
      days: Array.from({ length: 30 }, (_, idx) => {
        const dayNum = idx + 1;
        const date = `2026-11-${String(dayNum).padStart(2, '0')}`;
        return {
          date,
          asr_audio_s: idx === 25 ? 1100 : 0,
          llm_input_tokens: idx === 25 ? 140000 : 0,
          llm_output_tokens: idx === 25 ? 20000 : 0,
          embedding_tokens: idx === 25 ? 4500 : 0,
          estimated_cost_cny: idx === 25 ? 0.47 : 0,
          has_mock_usage: false,
        };
      }),
    };

    const qwenProvider: UsageByProviderResponse = {
      ...SAMPLE_BY_PROVIDER,
      items: [
        {
          kind: 'llm',
          provider: 'qwen',
          model: 'qwen-plus',
          is_mock: false,
          record_count: 193,
          audio_s: 0,
          input_tokens: 145300,
          output_tokens: 34500,
          estimated_cost_cny: 0.5,
          unit_price_ref: {
            basis: 'provider_table',
            label: '入 ¥0.0008 / 出 ¥0.002',
            unit: '1k_tokens',
            cny_per_unit: null,
            input_cny_per_1k: 0.0008,
            output_cny_per_1k: 0.002,
            updated_at: '2026-12-06',
          },
        },
      ],
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/v1/usage/summary')) return jsonRes(SAMPLE_SUMMARY);
      if (url.includes('/api/v1/usage/by-provider')) return jsonRes(qwenProvider);
      if (url.includes('/api/v1/usage/daily')) return jsonRes(days30);
      return jsonRes({});
    });

    useConnectionStore.setState({
      apiClient: new LocalCoreApiClient({
        baseUrl: 'http://127.0.0.1:54321',
        token: 't'.repeat(64),
        fetchFn: fetchMock,
      }),
    });

    render(<UsageOverviewPage />);
    const card = await screen.findByTestId('usage-daily-trend-card');
    expect(card.className).toContain('min-w-0');
    expect(card.className).toContain('overflow-hidden');

    // Dense 30-day bars have NO inner text labels (preventing flex intrinsic-width overflow)
    const bar26 = await screen.findByTestId('usage-daily-bar-2026-11-26');
    expect(bar26.textContent).toBe('');

    // Separate X-axis renders sparse tick labels only (<= 8 ticks for 30 days)
    const xaxis = screen.getByTestId('usage-daily-xaxis');
    expect(xaxis.children.length).toBeGreaterThanOrEqual(5);
    expect(xaxis.children.length).toBeLessThanOrEqual(8);

    // Real preset provider 'qwen' renders friendly DashScope Chinese name
    expect(screen.getByTestId('usage-provider-row-llm-qwen')).toHaveTextContent(
      '阿里云百炼 · qwen-plus',
    );
  });
});
