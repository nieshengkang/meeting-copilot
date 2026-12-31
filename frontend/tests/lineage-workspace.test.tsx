import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { webcrypto } from 'node:crypto';
import { LineageWorkspace } from '../src/agent/LineageWorkspace';
import type { LineageMeetingChoice } from '../src/agent/topicScope';
import { ApiClientError, LocalCoreApiClient } from '../src/services/apiClient';
import { useMeetingStore } from '../src/stores/meetingStore';

const originalBookmarks = useMeetingStore.getState().bookmarkedSegmentIds;

afterEach(() => {
  cleanup();
  useMeetingStore.setState({ bookmarkedSegmentIds: originalBookmarks });
  vi.unstubAllGlobals();
});

function setup(pause = false) {
  vi.stubGlobal('crypto', webcrypto);
  const meetings = [3, 2, 1].map((day): LineageMeetingChoice => ({
    id: 'm' + day, title: '评审' + day, status: 'ended', source_mode: 'live',
    started_at: '2025-03-0' + day + 'T12:00:00Z', ended_at: '2025-03-0' + day + 'T12:30:00Z',
    duration_s: 1800, speaker_count: 1, utterance_count: 1, segment_count: 1,
    has_summary: false, offset: 0,
  }));
  const texts: Record<string, string> = {
    m3: '决定支付回调延迟时先查支付状态再关单。', m1: '决定库存锁定时长为15分钟。',
  };
  const task_id = 'a'.repeat(32);
  const calls: Array<{ path: string; body: Record<string, unknown>; method?: string }> = [];
  const bodies: string[] = [];
  const segments: string[] = [];
  let generation = 0;
  const api = new LocalCoreApiClient({
    baseUrl: 'http://127.0.0.1:19878', token: 'fixture',
    fetchFn: async (url, init) => {
      const path = new URL(String(url)).pathname;
      const body = JSON.parse(String(init?.body ?? '{}'));
      calls.push({ path, body, method: init?.method });
      if (path.endsWith('/meetings')) return Response.json({ items: meetings, total: meetings.length });
      const id = path.split('/').at(-2)!;
      if (path.endsWith('/utterances')) {
        bodies.push(id);
        return Response.json({ items: [{
          meeting_id: id, utterance_id: 'u' + id, speaker_id: 's1', speaker_name: '发言人',
          start_ms: 500, end_ms: 2500, channel: 'loopback', text: texts[id],
        }] });
      }
      if (path.endsWith('/segments')) {
        segments.push(id);
        return Response.json({ segments: [{
          meeting_id: id, segment_id: 'seg' + id, utterance_ids: ['u' + id], is_merged: false,
        }] });
      }
      if (path.endsWith('/tasks')) {
        generation = body.generation;
        return Response.json({ task_id, generation, snapshot: body.snapshot, state: 'RUNNING' });
      }
      if (path.endsWith('/candidates')) {
        return Response.json({ task_id, generation, state: pause ? 'WAITING_INPUT' : 'DONE' });
      }
      if (path.endsWith('/resume')) {
        const keep = body.action === 'keep_pending';
        return Response.json({
          task_id, generation, state: keep ? 'DONE' : 'CANCELLED',
          action: body.action, pending_slots: keep ? [1] : [],
        });
      }
      if (path.endsWith('/cancel')) return Response.json({ task_id, generation, state: 'CANCELLED' });
      if (init?.method === 'DELETE') return Response.json({ released: true });
      if (path.endsWith(task_id)) return Response.json({
        task_id, generation, state: 'WAITING_INPUT', slots: [1], pause_id: 'c'.repeat(32), remaining_ms: 100_000,
      });
      throw Error('Unexpected route');
    },
  });
  return { meetings, api, texts, calls, bodies, segments };
}

function chooseCurrent() {
  fireEvent.change(screen.getByLabelText('主会'), { target: { value: 'm3' } });
}

function submit() {
  fireEvent.click(screen.getByRole('button', { name: '加载跨会脉络' }));
}

it('reads only explicit selections, submits opaque references and verifies citations before jumping', async () => {
  const { meetings, api, texts, calls, bodies } = setup();
  const onJumpToSource = vi.fn();
  render(<LineageWorkspace {...{ meetings, api, onJumpToSource }} view="history-line" />);
  chooseCurrent();
  fireEvent.click(screen.getByRole('checkbox', { name: /评审1/ }));
  fireEvent.change(screen.getByLabelText('主题关键词'), { target: { value: ' 支付回调 ' } });
  expect(bodies).toEqual([]);
  submit();
  expect(await screen.findByTestId('w30-timeline-disclosure')).toHaveTextContent('中间 1 场会议');
  expect(bodies).toEqual(['m3', 'm1']);
  const create = calls.find((c) => c.path.endsWith('/tasks'))!.body;
  expect(create).toMatchObject({
    kind: 'lineage', scope: {
      current: { meeting_id: 'm3', offset: 0 }, prior: [{ meeting_id: 'm1', offset: 0 }], topic: '支付回调',
    },
  });
  const submitBody = calls.find((c) => c.path.endsWith('/candidates'))!.body;
  expect(submitBody).toMatchObject({
    snapshot: create.snapshot, generation: create.generation,
    items: [{ slot: 1, refs: [{ meeting_id: 'm3', row: 0, utterance_id: 'um3' }] }],
  });
  expect(JSON.stringify(submitBody)).not.toContain(texts.m3);
  fireEvent.click(screen.getByRole('button', { name: /查看依据/ }));
  fireEvent.click(await screen.findByRole('button', { name: '定位原句' }));
  await waitFor(() => expect(onJumpToSource).toHaveBeenCalledWith({
    meeting_id: 'm3', row: 0, utterance_id: 'um3',
  }));
  texts.m1 = '已修改的前序会议发言';
  fireEvent.click(screen.getByRole('button', { name: '定位原句' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('已清空脉络');
  expect(screen.queryByTestId('w30-timeline')).toBeNull();
  expect(onJumpToSource).toHaveBeenCalledTimes(1);
  expect(bodies).not.toContain('m2');
});

it('rechecks the snapshot on view changes, reads bookmarked segments and clears the quiz on deletion', async () => {
  const { api, meetings, segments, bodies } = setup();
  useMeetingStore.setState({ bookmarkedSegmentIds: { segm3: true } });
  const { rerender } = render(<LineageWorkspace {...{ meetings, api }} view="history-line" />);
  chooseCurrent();
  submit();
  await screen.findByTestId('w30-timeline');
  expect(segments).toEqual([]);
  rerender(<LineageWorkspace {...{ meetings, api }} view="coach" />);
  fireEvent.click(await screen.findByRole('button', { name: '选为复习原句' }));
  fireEvent.click(await screen.findByTestId('w30-coach-option-0'));
  expect(await screen.findByTestId('w30-coach-feedback')).toHaveAttribute('data-correct', 'true');
  expect(segments).toEqual(['m3']);
  expect(new Set(bodies)).toEqual(new Set(['m3']));
  rerender(<LineageWorkspace meetings={meetings.slice(0, 1)} api={api} view="coach" />);
  expect(screen.getByTestId('w30-coach-feedback')).toBeVisible();
  rerender(<LineageWorkspace meetings={[]} api={api} view="coach" />);
  expect(screen.queryByTestId('w30-coach')).toBeNull();
  expect(screen.getByRole('alert')).toHaveTextContent('已删除');
});

it('keeps server-pending slots unscored even after keep_pending', async () => {
  const { api, meetings, calls } = setup(true);
  useMeetingStore.setState({ bookmarkedSegmentIds: { segm3: true } });
  render(<LineageWorkspace {...{ meetings, api }} view="coach" />);
  chooseCurrent();
  submit();
  const keep = await screen.findByRole('button', { name: '保留待核' });
  expect(screen.getByTestId('w30-timeline-entry-1')).toHaveAttribute('data-status', 'ambiguous');
  expect(screen.queryByTestId('w30-coach')).toBeNull();
  fireEvent.click(keep);
  fireEvent.click(await screen.findByRole('button', { name: '选为复习原句' }));
  await waitFor(() => expect(screen.getByTestId('w30-coach-readonly'))
    .toHaveAttribute('data-readonly-reason', 'uncertain_or_caution'));
  expect(calls.find((c) => c.path.endsWith('/resume'))!.body).toMatchObject({
    action: 'keep_pending', pause_id: 'c'.repeat(32),
  });
  expect(calls.some((c) => c.method === 'DELETE')).toBe(true);
});

it('cancels an obsolete read and never submits its late result', async () => {
  const { api, meetings, calls } = setup();
  let finish!: () => void;
  const read = vi.spyOn(api, 'getMeetingUtterances').mockImplementationOnce(
    () => new Promise((resolve) => { finish = () => resolve([]); }),
  );
  render(<LineageWorkspace {...{ meetings, api }} view="history-line" />);
  chooseCurrent();
  submit();
  await waitFor(() => expect(read).toHaveBeenCalledOnce());
  fireEvent.change(screen.getByLabelText('主题关键词'), { target: { value: '新主题' } });
  expect(read.mock.calls[0]![1]?.aborted).toBe(true);
  await act(async () => finish());
  expect(calls.some((c) => c.path.includes('/agent/tasks'))).toBe(false);
  expect(screen.queryByTestId('w30-timeline')).toBeNull();
});

it.each([['重新选会', 'reselect'], ['取消核查', 'cancel']])(
  'retires a paused task via %s without re-reading the bodies',
  async (label, action) => {
    const { api, meetings, calls, bodies } = setup(true);
    render(<LineageWorkspace {...{ meetings, api }} view="history-line" />);
    chooseCurrent();
    submit();
    fireEvent.click(await screen.findByRole('button', { name: label }));
    await waitFor(() => expect(calls.some((c) => c.method === 'DELETE')).toBe(true));
    expect(calls.find((c) => c.path.endsWith('/resume'))!.body.action).toEqual(action);
    expect(bodies).toEqual(['m3']);
    expect(screen.queryByTestId('w30-timeline')).toBeNull();
    expect(screen.getByLabelText('主会')).toHaveValue(action === 'reselect' ? '' : 'm3');
  },
);

it('clears all derived views if server-side resume detects stale data', async () => {
  const { api, meetings } = setup(true);
  vi.spyOn(api, 'resumeLineageTask').mockRejectedValueOnce(new ApiClientError('stale', 409, 'AGENT_STALE'));
  const { rerender } = render(<LineageWorkspace {...{ meetings, api }} view="history-line" />);
  chooseCurrent();
  submit();
  fireEvent.click(await screen.findByRole('button', { name: '保留待核' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('已变化');
  expect(screen.queryByTestId('w30-timeline')).toBeNull();
  rerender(<LineageWorkspace {...{ meetings, api }} view="coach" />);
  expect(screen.queryByTestId('w30-coach')).toBeNull();
});

it('does not recreate a removed bookmark after a late verification', async () => {
  const { api, meetings } = setup();
  useMeetingStore.setState({ bookmarkedSegmentIds: { segm3: true, unrelated: true } });
  render(<LineageWorkspace {...{ meetings, api }} view="coach" />);
  chooseCurrent();
  submit();
  const pick = await screen.findByRole('button', { name: '选为复习原句' });
  const read = api.getMeetingUtterances.bind(api);
  let finish!: () => void;
  const pending = new Promise<void>((resolve) => { finish = resolve; });
  const spy = vi.spyOn(api, 'getMeetingUtterances').mockImplementationOnce(async (...args) => {
    await pending;
    return read(...args);
  });
  fireEvent.click(pick);
  await waitFor(() => expect(spy).toHaveBeenCalledOnce());
  act(() => useMeetingStore.setState({ bookmarkedSegmentIds: { unrelated: true } }));
  await act(async () => { finish(); await pending; });
  await screen.findByTestId('w30-study-empty');
  expect(screen.queryByTestId('w30-coach-scorable')).toBeNull();
});
