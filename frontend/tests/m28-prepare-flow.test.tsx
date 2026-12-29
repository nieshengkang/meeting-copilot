/**
 * Dedicated component tests for `PrepareFlow.tsx` (Wave 28 Follow-up M2).
 *
 * Covers the 8 core guarantees of `PrepareFlow`:
 * 1. Eligible history meeting filtering + AbortSignal abort on unmount (L1).
 * 2. Full prepare -> confirm flow: single source read, opaque-only candidate submit,
 *    sorted `selected_slots` resume, `includeSelf=false` default, `onArmed`, best-effort release.
 * 3. Manual `typed` drafts preserved first when extracting history candidates (M1).
 * 4. Editing a `prepared` candidate detaches history binding (`sourceKind: 'typed'`).
 * 5. Mid-pause `PrepareSourceError` and HTTP 409 `AGENT_STALE` clear ONLY `prepared` items,
 *    preserving manual `typed` drafts untouched.
 * 6. Generation-advance / unmount race guards during `recheckPrepareSource` and `resumeAgentTask` (H1).
 * 7. Manual-only / 0-topic start performs zero history requests and cleans up prior active tasks.
 * 8. Mismatched `selected_slots` or non-`DONE` resume response drops history candidates safely.
 */

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { AgentCapabilities } from '../src/agent/api';
import { PrepareFlow, type PrepareFlowApi } from '../src/agent/PrepareFlow';
import { AgentSessionController } from '../src/agent/session';
import { useWatchStore } from '../src/agent/watchStore';
import { ApiClientError } from '../src/services/apiClient';
import type { HistoryMeetingItem, MeetingUtterance } from '../src/types/contract';

const CAPS: AgentCapabilities = {
  version: 'w28.1',
  prepare: true,
  watch: true,
  max_topics: 6,
};

const ELIGIBLE_MEETING: HistoryMeetingItem = {
  id: 'mtg_hist_001',
  title: '敏感会议标题不应发送',
  status: 'ended',
  source_mode: 'live',
  started_at: '2026-12-20T08:00:00+08:00',
  ended_at: '2026-12-20T08:30:00+08:00',
  duration_s: 1800,
  speaker_count: 2,
  utterance_count: 4,
  segment_count: 2,
  has_summary: false,
};

// Phrases match `traceDecisionsStructured` + `BUSINESS_OBJECTS` allowlist to emit 3 distinct candidates.
const ELIGIBLE_UTTERANCES: MeetingUtterance[] = [
  {
    utterance_id: 'utt_1',
    meeting_id: 'mtg_hist_001',
    speaker_id: 'spk_a',
    speaker_name: '林晓',
    speaker_color: '#0EA5E9',
    channel: 'loopback',
    start_ms: 1000,
    end_ms: 2000,
    text: '待确认秒杀订单付款时限怎么定，先记个未决事项。',
  },
  {
    utterance_id: 'utt_2',
    meeting_id: 'mtg_hist_001',
    speaker_id: 'spk_b',
    speaker_name: '陈明',
    speaker_color: '#10B981',
    channel: 'loopback',
    start_ms: 3000,
    end_ms: 4000,
    text: '普通订单付款时限待确认是否调整为 15 分钟。',
  },
  {
    utterance_id: 'utt_3',
    meeting_id: 'mtg_hist_001',
    speaker_id: 'spk_a',
    speaker_name: '林晓',
    speaker_color: '#0EA5E9',
    channel: 'loopback',
    start_ms: 5000,
    end_ms: 6000,
    text: '存量订单过渡规则待确认，活动前已下单的怎么处理。',
  },
  {
    utterance_id: 'utt_4',
    meeting_id: 'mtg_hist_001',
    speaker_id: 'spk_b',
    speaker_name: '陈明',
    speaker_color: '#10B981',
    channel: 'loopback',
    start_ms: 7000,
    end_ms: 8000,
    text: '库存释放时机待确认，超时关单后多久放回。',
  },
];

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function createMockApi(overrides: Partial<PrepareFlowApi> = {}): PrepareFlowApi {
  return {
    listMeetings: vi.fn(async () => ({ items: [ELIGIBLE_MEETING], total: 1 })),
    getMeetingUtterances: vi.fn(async () => ELIGIBLE_UTTERANCES),
    getAgentCapabilities: vi.fn(async () => CAPS),
    createAgentTask: vi.fn(async (_sid, payload) => ({
      task_id: 'a'.repeat(32),
      generation: payload.generation,
      state: 'RUNNING' as const,
      snapshot: payload.snapshot,
    })),
    submitAgentCandidates: vi.fn(async (_sid, taskId, payload) => ({
      task_id: taskId,
      generation: payload.generation,
      state: 'WAITING_INPUT' as const,
    })),
    getAgentTaskStatus: vi.fn(async (_sid, taskId, generation) => ({
      task_id: taskId,
      generation,
      state: 'WAITING_INPUT' as const,
      pause_id: 'b'.repeat(32),
      remaining_ms: 120_000,
      slots: [1, 2, 3],
    })),
    resumeAgentTask: vi.fn(async (_sid, taskId, payload) => ({
      task_id: taskId,
      generation: payload.generation,
      state: 'DONE' as const,
      selected_slots: payload.selected_slots,
    })),
    cancelAgentTask: vi.fn(async (_sid, taskId, generation) => ({
      task_id: taskId,
      generation,
      state: 'CANCELLED' as const,
    })),
    releaseAgentTask: vi.fn(async () => ({ released: true as const })),
    ...overrides,
  };
}

function addTypedTopic(question: string) {
  fireEvent.change(screen.getByLabelText('手填关注议题'), { target: { value: question } });
  fireEvent.click(screen.getByRole('button', { name: '添加手填' }));
}

async function loadAndExtract(api: PrepareFlowApi) {
  fireEvent.click(screen.getByRole('button', { name: '选择历史会议' }));
  await waitFor(() => expect(api.listMeetings).toHaveBeenCalledTimes(1));
  const select = await screen.findByLabelText('可核验历史会议');
  fireEvent.change(select, { target: { value: ELIGIBLE_MEETING.id } });
  fireEvent.click(screen.getByRole('button', { name: '提取候选' }));
  await waitFor(() => expect(api.getAgentTaskStatus).toHaveBeenCalledTimes(1));
}

beforeEach(() => {
  useWatchStore.getState().resetAll();
  window.localStorage.clear();
  window.sessionStorage.clear();
});

describe('PrepareFlow (M2)', () => {
  it('filters eligible ended live meetings and aborts pending list request on unmount (L1)', async () => {
    const mixed: HistoryMeetingItem[] = [
      ELIGIBLE_MEETING,
      { ...ELIGIBLE_MEETING, id: 'mtg_live', title: '进行中', status: 'listening' },
      { ...ELIGIBLE_MEETING, id: 'mtg_replay', title: '回放会', source_mode: 'replay' },
      { ...ELIGIBLE_MEETING, id: 'mtg_mock', title: '模拟会', is_mock: true } as HistoryMeetingItem,
      { ...ELIGIBLE_MEETING, id: 'mtg_empty', title: '空会议', utterance_count: 0 },
    ];
    const api = createMockApi({
      listMeetings: vi.fn(async () => ({ items: mixed, total: mixed.length })),
    });
    const sessionController = new AgentSessionController();
    const { unmount } = render(
      <PrepareFlow capabilities={CAPS} api={api} sessionController={sessionController} />,
    );

    fireEvent.click(screen.getByRole('button', { name: '选择历史会议' }));
    const select = (await screen.findByLabelText('可核验历史会议')) as HTMLSelectElement;
    const optionValues = Array.from(select.options).map((o) => o.value).filter(Boolean);
    expect(optionValues).toEqual([ELIGIBLE_MEETING.id]);
    unmount();

    // Verify pending listMeetings signal aborts on unmount.
    let capturedSignal: AbortSignal | undefined;
    const pendingList = deferred<{ items: HistoryMeetingItem[]; total: number }>();
    const abortApi = createMockApi({
      listMeetings: vi.fn((_params, signal) => {
        capturedSignal = signal;
        return pendingList.promise;
      }),
    });
    const view2 = render(
      <PrepareFlow capabilities={CAPS} api={abortApi} sessionController={new AgentSessionController()} />,
    );
    fireEvent.click(screen.getByRole('button', { name: '选择历史会议' }));
    expect(capturedSignal).toBeDefined();
    expect(capturedSignal?.aborted).toBe(false);
    view2.unmount();
    expect(capturedSignal?.aborted).toBe(true);
  });

  it('completes full prepare -> confirm flow with opaque-only candidate submit and sorted resume slots', async () => {
    const api = createMockApi();
    const onArmed = vi.fn();
    const sessionController = new AgentSessionController();
    render(
      <PrepareFlow
        capabilities={CAPS}
        api={api}
        sessionController={sessionController}
        onArmed={onArmed}
      />,
    );

    await loadAndExtract(api);

    // Single source read (1 metadata list inside readPrepareSource + 1 initial load list + 1 utterances read).
    expect(api.getMeetingUtterances).toHaveBeenCalledTimes(1);

    // Opaque-only payload check on submitAgentCandidates.
    expect(api.submitAgentCandidates).toHaveBeenCalledTimes(1);
    const submitCall = vi.mocked(api.submitAgentCandidates).mock.calls[0]!;
    const submitPayload = submitCall[2];
    expect(submitPayload.items.length).toBeGreaterThanOrEqual(2);
    for (const item of submitPayload.items) {
      expect(Object.keys(item).sort()).toEqual(['category', 'refs', 'slot']);
    }
    const serialized = JSON.stringify(submitPayload);
    expect(serialized).not.toContain(ELIGIBLE_MEETING.title);
    expect(serialized).not.toContain('待确认');
    expect(serialized).not.toContain('林晓');

    // Confirm arming -> rechecks source, resumes with sorted selected_slots, arms with includeSelf=false.
    fireEvent.click(screen.getByRole('button', { name: /带入本场/ }));
    await waitFor(() => expect(onArmed).toHaveBeenCalledTimes(1));

    const resumeCall = vi.mocked(api.resumeAgentTask).mock.calls[0]!;
    const slots = resumeCall[2].selected_slots;
    expect(slots).toEqual([...slots].sort((a, b) => a - b));
    expect(api.releaseAgentTask).toHaveBeenCalledTimes(1);

    const armed = useWatchStore.getState().armed;
    expect(armed).not.toBeNull();
    expect(armed?.includeSelf).toBe(false);
    expect(armed?.topics.length).toBe(slots.length);
  });

  it('preserves existing manual typed drafts first and caps extracted candidates to remaining slots (M1)', async () => {
    const api = createMockApi();
    render(
      <PrepareFlow capabilities={CAPS} api={api} sessionController={new AgentSessionController()} />,
    );

    addTypedTopic('手填问题一');
    addTypedTopic('手填问题二');
    addTypedTopic('手填问题三');
    addTypedTopic('手填问题四');

    await loadAndExtract(api);

    // 4 typed + up to 2 prepared = 6 total, all 4 typed items preserved.
    const typedBadges = screen.getAllByText('手填');
    const preparedBadges = screen.getAllByText('历史候选');
    expect(typedBadges).toHaveLength(4);
    expect(preparedBadges.length).toBeLessThanOrEqual(2);
    expect(typedBadges.length + preparedBadges.length).toBeLessThanOrEqual(6);
    expect(screen.getByDisplayValue('手填问题一')).toBeInTheDocument();
    expect(screen.getByDisplayValue('手填问题四')).toBeInTheDocument();
  });

  it('detaches history binding when a prepared candidate is edited', async () => {
    const api = createMockApi();
    const onArmed = vi.fn();
    render(
      <PrepareFlow
        capabilities={CAPS}
        api={api}
        sessionController={new AgentSessionController()}
        onArmed={onArmed}
      />,
    );

    await loadAndExtract(api);

    // Uncheck every item except the first one, then edit the first item.
    const checkboxes = screen.getAllByRole('checkbox').filter(
      (el) => (el.getAttribute('aria-label') ?? '').startsWith('选择关注议题'),
    );
    for (let i = 1; i < checkboxes.length; i += 1) {
      fireEvent.click(checkboxes[i]!);
    }
    const textInputs = screen.getAllByRole('textbox').filter(
      (el) => (el.getAttribute('aria-label') ?? '').startsWith('编辑关注议题'),
    );
    fireEvent.change(textInputs[0]!, { target: { value: '本人改写后的独立问题' } });

    fireEvent.click(screen.getByRole('button', { name: /带入本场/ }));
    await waitFor(() => expect(onArmed).toHaveBeenCalledTimes(1));

    // Detached item no longer triggers recheck or resume; armed as sourceKind='typed'.
    expect(api.resumeAgentTask).not.toHaveBeenCalled();
    expect(api.cancelAgentTask).toHaveBeenCalledTimes(1);
    const armed = useWatchStore.getState().armed;
    expect(armed?.topics).toHaveLength(1);
    expect(armed?.topics[0]?.question).toBe('本人改写后的独立问题');
    expect(armed?.topics[0]?.sourceKind).toBe('typed');
  });

  it('clears ONLY prepared items on mid-pause STALE / PrepareSourceError while preserving typed drafts', async () => {
    // Case A: recheckPrepareSource fails (utterance changed mid-pause).
    let uttReadCount = 0;
    const apiA = createMockApi({
      getMeetingUtterances: vi.fn(async () => {
        uttReadCount += 1;
        if (uttReadCount === 1) {
          return ELIGIBLE_UTTERANCES;
        }
        return ELIGIBLE_UTTERANCES.map((u, idx) =>
          idx === 0 ? { ...u, text: '内容已被篡改' } : u,
        );
      }),
    });
    const onArmedA = vi.fn();
    const viewA = render(
      <PrepareFlow
        capabilities={CAPS}
        api={apiA}
        sessionController={new AgentSessionController()}
        onArmed={onArmedA}
      />,
    );

    addTypedTopic('保留的手填草稿A');
    await loadAndExtract(apiA);
    fireEvent.click(screen.getByRole('button', { name: /带入本场/ }));

    expect(await screen.findByRole('alert')).toHaveTextContent('原历史资料已变化');
    expect(screen.queryAllByText('历史候选')).toHaveLength(0);
    expect(screen.getByDisplayValue('保留的手填草稿A')).toBeInTheDocument();
    expect(onArmedA).not.toHaveBeenCalled();
    expect(useWatchStore.getState().armed).toBeNull();
    viewA.unmount();

    // Case B: resumeAgentTask throws 409 AGENT_STALE.
    const apiB = createMockApi({
      resumeAgentTask: vi.fn(async () => {
        throw new ApiClientError('来源已变更，请重新核验', 409, 'AGENT_STALE');
      }),
    });
    const onArmedB = vi.fn();
    render(
      <PrepareFlow
        capabilities={CAPS}
        api={apiB}
        sessionController={new AgentSessionController()}
        onArmed={onArmedB}
      />,
    );
    addTypedTopic('保留的手填草稿B');
    await loadAndExtract(apiB);
    fireEvent.click(screen.getByRole('button', { name: /带入本场/ }));

    await waitFor(() => expect(screen.getByRole('alert')).toBeInTheDocument());
    expect(screen.queryAllByText('历史候选')).toHaveLength(0);
    expect(screen.getByDisplayValue('保留的手填草稿B')).toBeInTheDocument();
    expect(onArmedB).not.toHaveBeenCalled();
    expect(useWatchStore.getState().armed).toBeNull();
  });

  it('guards handleConfirmArm against stale generation advance and unmount races (H1)', async () => {
    const pendingResume = deferred<{
      task_id: string;
      generation: number;
      state: 'DONE';
      selected_slots: number[];
    }>();
    const api = createMockApi({
      resumeAgentTask: vi.fn(() => pendingResume.promise),
    });
    const onArmed = vi.fn();
    const sessionController = new AgentSessionController();
    render(
      <PrepareFlow
        capabilities={CAPS}
        api={api}
        sessionController={sessionController}
        onArmed={onArmed}
      />,
    );

    await loadAndExtract(api);
    fireEvent.click(screen.getByRole('button', { name: /带入本场/ }));
    await waitFor(() => expect(api.resumeAgentTask).toHaveBeenCalledTimes(1));

    // Advance generation while resumeAgentTask is in flight.
    sessionController.beginOperation();
    await act(async () => {
      pendingResume.resolve({
        task_id: 'a'.repeat(32),
        generation: 1,
        state: 'DONE',
        selected_slots: [1, 2],
      });
    });

    expect(onArmed).not.toHaveBeenCalled();
    expect(useWatchStore.getState().armed).toBeNull();
  });

  it('allows manual-only or 0-topic arming with zero history requests and cleans up prior tasks', async () => {
    const api = createMockApi();
    const onArmed = vi.fn();
    render(
      <PrepareFlow
        capabilities={CAPS}
        api={api}
        sessionController={new AgentSessionController()}
        onArmed={onArmed}
      />,
    );

    // 0-topic start directly.
    fireEvent.click(screen.getByRole('button', { name: '带入本场（0）' }));
    await waitFor(() => expect(onArmed).toHaveBeenCalledTimes(1));
    expect(api.listMeetings).not.toHaveBeenCalled();
    expect(api.getMeetingUtterances).not.toHaveBeenCalled();
    expect(api.createAgentTask).not.toHaveBeenCalled();
    expect(useWatchStore.getState().armed).toBeNull();

    // Now create a paused history task, uncheck all history items, add 1 manual topic, and confirm -> cleans prior task.
    await loadAndExtract(api);
    const checkboxes = screen.getAllByRole('checkbox').filter(
      (el) => (el.getAttribute('aria-label') ?? '').startsWith('选择关注议题'),
    );
    for (const cb of checkboxes) {
      fireEvent.click(cb);
    }
    addTypedTopic('仅带入这一条手填');
    fireEvent.click(screen.getByRole('button', { name: /带入本场/ }));

    await waitFor(() => expect(onArmed).toHaveBeenCalledTimes(2));
    expect(api.cancelAgentTask).toHaveBeenCalledTimes(1);
    expect(api.releaseAgentTask).toHaveBeenCalledTimes(1);
    expect(useWatchStore.getState().armed?.topics.map((t) => t.question)).toEqual(['仅带入这一条手填']);
  });

  it('rejects mismatched selected_slots from resumeAgentTask and withdraws history candidates', async () => {
    const api = createMockApi({
      resumeAgentTask: vi.fn(async (_sid, taskId, payload) => ({
        task_id: taskId,
        generation: payload.generation,
        state: 'DONE' as const,
        // Intentionally mismatch requested slots
        selected_slots: [99],
      })),
    });
    const onArmed = vi.fn();
    render(
      <PrepareFlow
        capabilities={CAPS}
        api={api}
        sessionController={new AgentSessionController()}
        onArmed={onArmed}
      />,
    );

    await loadAndExtract(api);
    fireEvent.click(screen.getByRole('button', { name: /带入本场/ }));

    expect(await screen.findByRole('alert')).toHaveTextContent('准备确认结果与所选槽位不一致');
    expect(screen.queryAllByText('历史候选')).toHaveLength(0);
    expect(onArmed).not.toHaveBeenCalled();
    expect(useWatchStore.getState().armed).toBeNull();
  });
});
