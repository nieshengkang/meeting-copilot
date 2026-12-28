import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { analyze } from '../src/review/report';
import type { ReviewSnapshot } from '../src/review/sources';
import { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import type { HistoryMeetingItem } from '../src/types/contract';

let HistoryPage: typeof import('../src/pages/HistoryPage').HistoryPage;
beforeAll(async () => {
  vi.stubEnv('MODE', 'production');
  ({ HistoryPage } = await import('../src/pages/HistoryPage'));
});
afterAll(() => vi.unstubAllEnvs());
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  useConnectionStore.setState({ apiClient: null });
});

// Pre-upgrade live meeting with no J4 source metadata.
const historical: HistoryMeetingItem = {
  id: 'mtg_a', status: 'ended', source_mode: 'live', title: '合成旧会',
  started_at: '2025-01-01T01:00:00Z', ended_at: '2025-01-01T02:00:00Z',
  duration_s: 3600, utterance_count: 1, speaker_count: 1, has_summary: false, segment_count: 0,
};

async function openReview() {
  vi.stubGlobal('Worker', class {
    onmessage?: (event: { data: ReturnType<typeof analyze> }) => void;
    terminate = vi.fn();
    postMessage(snapshot: ReviewSnapshot) {
      queueMicrotask(() => this.onmessage?.({ data: analyze(snapshot) }));
    }
  });
  const methods: string[] = [];
  const apiClient = new LocalCoreApiClient({
    baseUrl: 'http://127.0.0.1:1', token: 'synthetic',
    fetchFn: async (input, init) => {
      methods.push(init?.method ?? 'GET');
      const path = new URL(String(input)).pathname;
      if (path.endsWith('/meetings')) return Response.json({ items: [historical], total: 1 });
      if (path.endsWith('/summary')) return Response.json({}, { status: 404 });
      if (path.endsWith('/utterances')) return Response.json({ items: [{
        meeting_id: historical.id, utterance_id: 'u', speaker_id: 'spk', speaker_name: '甲',
        start_ms: 0, end_ms: 1000, text: '决定退款上限为100元。',
      }] });
      return Response.json({ items: [], total: 0 });
    },
  });
  useConnectionStore.setState({ apiClient, bridgeAvailable: true, wsState: 'connected' });
  render(<HistoryPage />);
  await screen.findByTestId('history-generate-summary-btn');
  fireEvent.click(screen.getByTestId('history-sidebar-mode-review'));
  expect(await screen.findByLabelText('评审会议')).toHaveValue(historical.id);
  return methods;
}

async function decisions() {
  fireEvent.click(screen.getByRole('button', { name: '生成评审草稿' }));
  const nav = within(await screen.findByRole('navigation', { name: '评审视图' }));
  expect(nav.getAllByRole('button').map(button => button.textContent)).toEqual([
    '需求对照', '决策追踪', '研发与测试', '会前准备',
  ]);
  fireEvent.click(nav.getByRole('button', { name: '决策追踪' }));
  expect(screen.getByRole('region', { name: '决策时间线' })).toHaveTextContent('100元');
}

describe('v1.15.3 正式渲染入口', () => {
  it.each([false, true])('没有完整的桌面授权时只能只读重建，删除前仍提示级联影响（部分接口 %s）', async partial => {
    const list = vi.fn();
    if (partial) vi.stubGlobal('copilotBridge', { decisionMemory: { list } });
    const methods = await openReview();
    expect(screen.queryByText('清理本机已确认记录')).toBeNull();
    await decisions();
    expect(screen.getByText(/本次未启用本机已确认记录/)).toBeVisible();
    expect(screen.queryByRole('region', { name: '本机已确认' })).toBeNull();
    expect(list).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('delete-meeting-btn-mtg_a'));
    expect(await screen.findByTestId('delete-meeting-confirm-dialog')).toHaveTextContent('后续修订和回执也会一并清除');
    expect(new Set(methods)).toEqual(new Set(['GET']));
  });

  it('桌面已授权仍需主动查阅，旧会不补签，切换视图释放查阅会话', async () => {
    const memory = {
      list: vi.fn().mockResolvedValue({ page_generation: 'pg', epoch: '1', items: [], more: false }),
      detail: vi.fn(), requestChange: vi.fn(), cancel: vi.fn().mockResolvedValue(undefined),
      checkResult: vi.fn(), openCleanup: vi.fn().mockResolvedValue('closed'),
    };
    vi.stubGlobal('copilotBridge', { decisionMemory: memory });
    const methods = await openReview();
    fireEvent.click(screen.getByRole('button', { name: '清理本机已确认记录' }));
    await waitFor(() => expect(screen.getByRole('button', { name: '生成评审草稿' })).toBeEnabled());
    expect(memory.openCleanup).toHaveBeenCalledOnce();
    await decisions();
    const panel = await screen.findByRole('region', { name: '本机已确认' });
    expect(panel).toHaveTextContent('已暂停新增确认、修订、重新确认和记录业务撤回');
    expect(panel).toHaveTextContent('升级前结束的会议不会自动生成决定');
    expect(panel).toHaveTextContent('旧会议请用“查阅全部历史”');
    expect(within(panel).queryByRole('button', { name: '确认决定' })).toBeNull();
    expect(memory.list).not.toHaveBeenCalled();
    fireEvent.click(within(panel).getByRole('button', { name: '查阅全部历史' }));
    await screen.findByText('所选会议与关键词下未找到相符记录。');
    expect(memory.list).toHaveBeenCalledWith({ selection: { meeting_ids: [historical.id], topic: '' }, view: 'history' });
    fireEvent.click(screen.getByRole('button', { name: '会前准备' }));
    expect(memory.cancel).toHaveBeenCalledWith({ page_generation: 'pg' });
    expect(memory.requestChange).not.toHaveBeenCalled();
    expect(new Set(methods)).toEqual(new Set(['GET']));
  });
});
