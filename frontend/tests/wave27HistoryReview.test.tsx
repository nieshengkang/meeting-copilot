import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { analyze } from '../src/review/report';
import type { ReviewSnapshot } from '../src/review/sources';
import { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import type { HistoryMeetingItem } from '../src/types/contract';

let HistoryPage: typeof import('../src/pages/HistoryPage').HistoryPage;
beforeAll(async () => {
  vi.stubEnv('MODE', 'review');
  ({ HistoryPage } = await import('../src/pages/HistoryPage'));
});
afterAll(() => vi.unstubAllEnvs());
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  useConnectionStore.setState({ apiClient: null });
});

function meeting(id: string, day: number): HistoryMeetingItem {
  return {
    id, status: 'ended', source_mode: 'live', title: '合成会议' + id,
    started_at: '2025-01-0' + day + 'T10:00:00Z', ended_at: '2025-01-0' + day + 'T11:00:00Z',
    duration_s: 3600, utterance_count: 1, speaker_count: 1, has_summary: false, segment_count: 0,
  };
}

/** Exercise the actual HistoryPage and client. Transport and worker scheduling are local doubles. */
async function fixture(rows = [meeting('A', 2), meeting('B', 1)]) {
  const reads: { id: string; signal?: AbortSignal | null }[] = [];
  const analyzed: string[] = [];
  const pause = { next: false };
  let finishSummary!: () => void;
  let releaseRead!: () => void;
  const summary = new Promise<void>(resolve => { finishSummary = resolve; });
  const delayed = new Promise<void>(resolve => { releaseRead = resolve; });
  vi.stubGlobal('Worker', class {
    onmessage?: (event: { data: ReturnType<typeof analyze> }) => void;
    terminate = vi.fn();
    postMessage(snapshot: ReviewSnapshot) {
      analyzed.push(snapshot.scope.current.id);
      queueMicrotask(() => this.onmessage?.({ data: analyze(snapshot) }));
    }
  });
  const api = new LocalCoreApiClient({
    baseUrl: 'http://127.0.0.1:1', token: 'local-fixture',
    fetchFn: async (input, init) => {
      const url = new URL(String(input));
      const [resource, id, field] = url.pathname.split('/').slice(3);
      if (!id) {
        if (resource !== 'meetings') return Response.json({ items: [], total: 0 });
        const offset = Number(url.searchParams.get('offset'));
        const limit = Number(url.searchParams.get('limit'));
        return Response.json({ items: rows.slice(offset, offset + limit), total: rows.length });
      }
      if (init?.method === 'DELETE') {
        if (rows.find(row => row.id === id)?.status === 'active') {
          return Response.json({ error: { code: 'MEETING_ALREADY_ACTIVE', message: 'INTERNAL_SENTINEL' } },
            { status: 409 });
        }
        rows.splice(rows.findIndex(row => row.id === id), 1);
        return Response.json({ meeting_id: id, deleted: true });
      }
      if (field === 'summary') {
        if (init?.method === 'GET') return Response.json({}, { status: 404 });
        await summary;
        return Response.json({ meeting_id: id, content_md: '迟到的纪要', revision: 1, template_id: 'prd_review' });
      }
      if (field === 'utterances') {
        reads.push({ id, signal: init?.signal });
        if (pause.next) {
          pause.next = false;
          await delayed; // Simulate a host that delivers a response despite cancellation.
        }
        return Response.json({ items: [{
          meeting_id: id, utterance_id: 'u', speaker_id: 'spk', speaker_name: '甲',
          start_ms: 0, end_ms: 1000, text: '决定退款上限为' + (id === 'A' ? '100' : '200') + '元。',
        }] });
      }
      return Response.json({ items: [] });
    },
  });
  useConnectionStore.setState({ apiClient: api, bridgeAvailable: true, wsState: 'connected' });
  render(<HistoryPage />);
  await screen.findByTestId('history-generate-summary-btn');
  await waitFor(() => expect(reads.length).toBeGreaterThan(0));
  return { finishSummary, releaseRead, reads, pause, rows, analyzed };
}

async function openReview() {
  fireEvent.click(screen.getByTestId('history-sidebar-mode-review'));
  await screen.findByLabelText('评审会议', {}, { timeout: 3000 });
}
const pick = (id: string) => fireEvent.change(screen.getByLabelText('评审会议'), { target: { value: id } });
const sidebar = (id: string) => within(screen.getByTestId('history-meeting-item-' + id))
  .getByRole('button', { name: /^合成会议/ });
const submit = () => fireEvent.click(screen.getByRole('button', { name: '生成评审草稿' }));

describe('H11 / M03 / M04 · 历史页选会与本地草稿的生存期', () => {
  it('左栏 A 到下拉 B 再点左栏 A，实际初读、复核和展示均使用 A', async () => {
    const { reads, analyzed } = await fixture();
    await openReview();
    expect(screen.getByLabelText('评审会议')).toHaveValue('A');
    reads.length = 0;
    pick('B');
    expect(sidebar('B')).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(sidebar('A'));
    expect(screen.getByLabelText('评审会议')).toHaveValue('A');
    expect(screen.getByTestId('history-sidebar-mode-review')).toHaveAttribute('aria-pressed', 'true');
    expect(reads).toEqual([]);
    submit();
    expect(await screen.findByText(/合成会议A · 全场评审/)).toBeVisible();
    expect(reads.map(x => x.id)).toEqual(['A', 'A']);
    expect(analyzed).toEqual(['A']);
  });

  it('A 的纪要迟到不清空 B 的草稿，B 的转写发生变化才清空', async () => {
    const { finishSummary, rows, analyzed } = await fixture();
    fireEvent.click(screen.getByTestId('history-generate-summary-btn'));
    await openReview();
    pick('B');
    submit();
    await screen.findByText('需求对照');
    await act(async () => { finishSummary(); });
    await screen.findByTestId('summary-badge-A');
    expect(screen.getByText(/合成会议B · 全场评审/)).toBeVisible();
    expect(sidebar('B')).toHaveAttribute('aria-pressed', 'true');
    expect(analyzed).toEqual(['B']);
    rows[1].utterance_count++;
    fireEvent.click(screen.getByTestId('refresh-history-btn'));
    expect(await screen.findByLabelText('评审会议')).toHaveValue('B');
    expect(screen.queryByText('需求对照')).not.toBeInTheDocument();
  });

  it.each(['换会', '关闭'] as const)('%s 中止正在读取的请求，迟到结果不能恢复，重开仍能生成', async action => {
    const { reads, pause, releaseRead, analyzed } = await fixture();
    await openReview();
    pick('B');
    pause.next = true;
    submit();
    await waitFor(() => expect(reads.at(-1)?.id).toBe('B'));
    const signal = reads.at(-1)?.signal;
    expect(signal?.aborted).toBe(false);
    if (action === '换会') fireEvent.click(sidebar('A'));
    else fireEvent.click(screen.getByTestId('history-sidebar-mode-meetings'));
    expect(signal?.aborted).toBe(true);
    await act(async () => { releaseRead(); });
    expect(analyzed).toEqual([]);
    if (action === '关闭') await openReview();
    submit();
    await screen.findByText('需求对照');
    expect(analyzed).toEqual([action === '换会' ? 'A' : 'B']);
  });

  it('从跨会待办点左栏回到会议详情，编辑纪要期间不切入评审', async () => {
    const { finishSummary } = await fixture();
    fireEvent.click(screen.getByTestId('history-sidebar-mode-actions'));
    expect(await screen.findByTestId('cross-meeting-action-items-view')).toBeVisible();
    expect(sidebar('A')).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(sidebar('B'));
    expect(await screen.findByTestId('history-selected-title')).toHaveTextContent('合成会议B');
    expect(screen.getByTestId('history-sidebar-mode-meetings')).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(await screen.findByTestId('history-generate-summary-btn'));
    await act(async () => { finishSummary(); });
    fireEvent.click(await screen.findByTestId('edit-summary-btn'));
    expect(screen.getByTestId('history-sidebar-mode-review')).toBeDisabled();
    fireEvent.click(screen.getByTestId('cancel-edit-summary-btn'));
    await openReview();
    expect(screen.getByLabelText('评审会议')).toHaveValue('B');
  });

  it('刷新发现评审目标已移除时清空选择，不能自动改用第一场', async () => {
    const { rows } = await fixture();
    await openReview();
    pick('B');
    submit();
    await screen.findByText('需求对照');
    rows.pop();
    fireEvent.click(screen.getByTestId('refresh-history-btn'));
    expect(await screen.findByLabelText('评审会议')).toHaveValue('');
    expect(sidebar('A')).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByRole('button', { name: '生成评审草稿' })).toBeDisabled();
  });

  it('评审中删除进行中的会议，409 安全提示在确认框内且不影响已生成的草稿', async () => {
    await fixture([meeting('A', 2), { ...meeting('B', 1), status: 'active', ended_at: null }]);
    await openReview();
    submit();
    await screen.findByText('需求对照');
    fireEvent.click(screen.getByTestId('delete-meeting-btn-B'));
    fireEvent.click(await screen.findByTestId('confirm-delete-meeting-btn-B'));
    const dialog = within(screen.getByTestId('delete-meeting-confirm-dialog'));
    expect(await dialog.findByRole('alert')).toHaveTextContent('请先结束会议再删除');
    expect(screen.queryByText(/INTERNAL_SENTINEL/)).not.toBeInTheDocument();
    fireEvent.click(dialog.getByRole('button', { name: '取消' }));
    expect(sidebar('B')).toBeVisible();
    expect(screen.getByText('需求对照')).toBeVisible();
    fireEvent.click(screen.getByTestId('delete-meeting-btn-A'));
    expect(within(screen.getByTestId('delete-meeting-confirm-dialog')).queryByRole('alert')).toBeNull();
  });

  it('从第 51 场的评审出处定位原话，保留会议时长与说话人数', async () => {
    const rows = Array.from({ length: 50 }, (_, index) => meeting(String(index), 2));
    await fixture([...rows, { ...meeting('B', 1), duration_s: 615, speaker_count: 3 }]);
    await openReview();
    // Scope accessible-name queries to the workspace instead of walking
    // every action in the 50-row sidebar for each click.
    const review = within(screen.getByRole('region', { name: '本地需求评审' }));
    fireEvent.click(review.getByRole('button', { name: '加载更早的会议' }));
    await waitFor(() => expect(review.getByLabelText('评审会议')).toHaveTextContent('合成会议B'));
    fireEvent.change(review.getByLabelText('评审会议'), { target: { value: 'B' } });
    fireEvent.click(review.getByRole('button', { name: '生成评审草稿' }));
    await review.findByText('需求对照');
    fireEvent.click(review.getByRole('button', { name: '决策追踪' }));
    const timeline = within(review.getByRole('region', { name: '决策时间线' }));
    fireEvent.click(timeline.getAllByRole('button', { name: /合成会议B/ })[0]);
    const evidence = within(await screen.findByRole('dialog'));
    fireEvent.click(await evidence.findByRole('button', { name: '离开草稿并定位转写' }));
    expect(await screen.findByTestId('history-utterance-u')).toHaveAttribute('data-highlighted', 'true');
    const header = screen.getByTestId('history-hero-card');
    expect(header).toHaveTextContent('合成会议B');
    expect(header).toHaveTextContent('00:10:15');
    expect(header).toHaveTextContent('3 位说话人');
  });

  it('在历史页删除正在评审的记录时清掉草稿，不自动改用下一场', async () => {
    await fixture();
    await openReview();
    submit();
    await screen.findByText('需求对照');
    fireEvent.click(screen.getByTestId('delete-meeting-btn-A'));
    fireEvent.click(await screen.findByTestId('confirm-delete-meeting-btn-A'));
    expect(await screen.findByLabelText('评审会议')).toHaveValue('');
    expect(screen.queryByText('需求对照')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '生成评审草稿' })).toBeDisabled();
  });
});
