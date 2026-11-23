import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { FloatingOverlayView } from '../src/components/meeting/FloatingOverlayView';
import { UsageOverviewPage } from '../src/pages/UsageOverviewPage';
import { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import { DEFAULT_APP_SETTINGS } from '../src/types/contract';

function jsonRes(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('SettingsPage Usage Card & Wave 4 Reviewer Polish (M5 AC-5 & AC-6)', () => {
  beforeEach(() => {
    localStorage.clear();
    useSettingsStore.getState().reset();
    useMeetingStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: false,
      wsState: 'connected',
      apiClient: null,
      lastWsError: null,
    });
  });

  it('renders local usage & cost estimation card in SettingsPage with mock mode ¥0.00 label and refresh support', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/v1/usage/summary')) {
        return jsonRes({
          meeting: {
            meeting_id: 'mtg_cur_1',
            asr_duration_s: 120.0,
            llm_input_tokens: 1800,
            llm_output_tokens: 650,
            embedding_tokens: 300,
            estimated_cost_cny: 0.0,
            has_mock_usage: true,
          },
          total: {
            meeting_count: 3,
            asr_duration_s: 360.0,
            llm_input_tokens: 5200,
            llm_output_tokens: 1900,
            embedding_tokens: 2400,
            estimated_cost_cny: 0.0,
            has_mock_usage: true,
          },
        });
      }
      if (url.endsWith('/api/v1/audio/devices')) {
        return jsonRes({ outputs: [], inputs: [], backend: 'mock', is_mock: true });
      }
      return jsonRes(DEFAULT_APP_SETTINGS);
    });

    const apiClient = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:54321',
      token: 't'.repeat(64),
      fetchFn: fetchMock,
    });
    useConnectionStore.setState({ apiClient });
    useMeetingStore.setState({ meetingId: 'mtg_cur_1' });

    render(<UsageOverviewPage />);

    expect(await screen.findByTestId('usage-meeting-cost')).toHaveTextContent(
      '¥0.00（演示模式）',
    );
    expect(screen.getByTestId('usage-total-cost')).toHaveTextContent('¥0.00（演示模式）');
    expect(screen.getByTestId('usage-total-card')).toHaveTextContent('共 3 场会议');
    expect(screen.getByTestId('usage-current-meeting-card')).toHaveTextContent('1,800');

    const usageCallsBefore = fetchMock.mock.calls.filter((c) =>
      String(c[0]).includes('/api/v1/usage/summary'),
    ).length;
    fireEvent.click(screen.getByTestId('usage-overview-refresh-btn'));
    await waitFor(() => {
      const usageCallsAfter = fetchMock.mock.calls.filter((c) =>
        String(c[0]).includes('/api/v1/usage/summary'),
      ).length;
      expect(usageCallsAfter).toBe(usageCallsBefore + 1);
    });
  });

  it('sets WebkitAppRegion drag on FloatingOverlayView header and no-drag on interactive buttons', () => {
    render(<FloatingOverlayView />);

    const header = screen.getByTestId('floating-drag-header');
    const styleRecord = header.style as unknown as Record<string, string>;
    const headerCss =
      styleRecord.webkitAppRegion ||
      styleRecord.WebkitAppRegion ||
      header.getAttribute('style') ||
      '';
    expect(headerCss.toLowerCase()).toContain('drag');

    const toggleBtn = screen.getByTestId('floating-toggle-listen-btn');
    const btnStyle = toggleBtn.style as unknown as Record<string, string>;
    const btnCss =
      btnStyle.webkitAppRegion ||
      btnStyle.WebkitAppRegion ||
      toggleBtn.getAttribute('style') ||
      '';
    expect(btnCss.toLowerCase()).toContain('no-drag');
  });

  it('syncs failed status and clears loading flags in meetingStore.handleWsError for segment_id and ask_id', () => {
    useMeetingStore.setState({
      explainingNow: true,
      askingQuestion: true,
      regeneratingSegmentIds: { seg_err_1: true },
      segments: [
        {
          segment_id: 'seg_err_1',
          meeting_id: 'mtg_1',
          seq_num: 1,
          speaker_id: 'spk_other',
          speaker_name: '他人',
          speaker_color: '#2563eb',
          start_ms: 0,
          end_ms: 1000,
          raw_text: '测试片段',
          utterance_ids: [],
          is_merged: false,
          status: 'streaming',
          explanation: null,
        },
      ],
      qas: [
        {
          ask_id: 'ask_err_1',
          meeting_id: 'mtg_1',
          question: '测试追问',
          answer_md: '',
          citations: [],
          is_mock: false,
          status: 'streaming',
        },
      ],
    });

    useMeetingStore.getState().handleWsError({
      code: 'EXPLAIN_TIMEOUT',
      message: '主备模型均超时',
      segment_id: 'seg_err_1',
    });

    const afterSegErr = useMeetingStore.getState();
    expect(afterSegErr.lastError).toBe('[EXPLAIN_TIMEOUT] 主备模型均超时');
    expect(afterSegErr.segments[0].status).toBe('failed');
    expect(afterSegErr.segments[0].explanation?.error_message).toBe('主备模型均超时');
    expect(afterSegErr.regeneratingSegmentIds['seg_err_1']).toBeUndefined();
    expect(afterSegErr.explainingNow).toBe(false);

    useMeetingStore.getState().handleWsError({
      code: 'PROVIDER_TIMEOUT',
      message: '追问超时',
      ask_id: 'ask_err_1',
    });

    const afterAskErr = useMeetingStore.getState();
    expect(afterAskErr.qas[0].status).toBe('failed');
    expect(afterAskErr.qas[0].error_message).toBe('追问超时');
    expect(afterAskErr.askingQuestion).toBe(false);
  });
});
