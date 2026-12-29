/**
 * Wave 28 Batch III tests — M28-FE-005 WrapDialog & MeetingPage integration.
 *
 * Covers W28-11-01 ~ W28-11-04:
 * - W28-11-01: 4-topic sample opens WrapDialog showing ONLY the 2 gap items (review, unseen);
 *   Esc closes only WrapDialog and restores focus to trigger; existing ask draft is preserved
 *   (no overwrite, zero auto-send); empty & idle draft fills draft only with zero auto-send.
 * - W28-11-02: no active watch, workerError, all-clear (cautious scope copy), and `incomplete`
 *   separated from `unseen`; never blocks stopping.
 * - W28-11-03: 「结束会议」in WrapDialog closes WrapDialog first and opens existing stop modal;
 *   existing MeetingPage stop button opens stop modal directly without WrapDialog.
 * - W28-11-04: cancel stop preserves meeting; duplicate confirm clicks emit only one stop control.
 * - Gate off: MeetingPage renders zero w28 wrap trigger or watch tab when disabled.
 */

import { useRef, useState } from 'react';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const observe = vi.hoisted(() => ({ tap: null as null | { onStatus?: (s: Record<string, unknown>) => void } }));
const mockFlags = vi.hoisted(() => ({ w28Enabled: true, watchRelayEnabled: false }));

vi.mock('../src/stores/connectionStore', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/stores/connectionStore')>();
  return {
    ...actual,
    registerWatchTap: (tap: { onStatus?: (s: Record<string, unknown>) => void }) => {
      observe.tap = tap;
      return actual.registerWatchTap(tap as never);
    },
  };
});

vi.mock('../src/agent/registry', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/agent/registry')>();
  return {
    ...actual,
    isW28BuildEnabled: (overrideFlag?: boolean) =>
      typeof overrideFlag === 'boolean' ? overrideFlag : mockFlags.w28Enabled,
    isW28WatchRelayEnabled: (overrideAgent?: boolean, overrideRelay?: boolean) =>
      actual.isW28WatchRelayEnabled(
        typeof overrideAgent === 'boolean' ? overrideAgent : mockFlags.w28Enabled,
        typeof overrideRelay === 'boolean' ? overrideRelay : mockFlags.watchRelayEnabled,
      ),
  };
});

import { WrapDialog } from '../src/agent/WrapDialog';
import { useWatchStore } from '../src/agent/watchStore';
import { MeetingPage } from '../src/pages/MeetingPage';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';

function seedActiveWatch(
  states: Array<'clear' | 'review' | 'unseen' | 'incomplete'>,
  options?: { workerError?: string; meetingId?: string },
) {
  const meetingId = options?.meetingId ?? 'mtg_w28_5';
  const topics = states.map((_, idx) => ({
    question: `议题 ${idx + 1}：是否已明确结论？`,
    sourceKind: 'prepared' as const,
  }));
  useWatchStore.getState().armTopics({ topics, includeSelf: false, nowMs: 1000 });
  useWatchStore.getState().noteControlStart({ connectionGeneration: 1, idleMeetingEpoch: 0, nowMs: 1100 });
  useWatchStore.getState().bindFromStatus({
    statusState: 'listening',
    meetingId,
    sourceMode: 'live',
    isMock: false,
    activeMeetingId: meetingId,
    storeMeetingId: meetingId,
    meetingEpoch: 1,
    connectionGeneration: 1,
    awaitingSessionStatus: false,
    nowMs: 1200,
  });
  const active = useWatchStore.getState().active!;
  const counts = { clear: 0, review: 0, unseen: 0, incomplete: 0 };
  const projections: Record<string, { topicId: string; state: 'clear' | 'review' | 'unseen' | 'incomplete'; refs: [] }> = {};
  active.topics.forEach((topic, idx) => {
    const st = states[idx] ?? 'unseen';
    counts[st] += 1;
    projections[topic.topicId] = { topicId: topic.topicId, state: st, refs: [] };
  });
  useWatchStore.getState().applyWorkerProjection({
    watchId: active.watchId,
    meetingEpoch: 1,
    policyGeneration: 1,
    inputVersion: 1,
    projections,
    counts,
    coverageGap: counts.incomplete > 0,
    ...(counts.incomplete > 0 ? { gapReason: '连接曾中断' } : {}),
  });
  if (options?.workerError) {
    useWatchStore.getState().setWorkerError(options.workerError);
  }
}

function seedListeningMeeting(meetingId = 'mtg_w28_5') {
  useMeetingStore.setState({
    meetingId,
    activeMeetingId: meetingId,
    hydratedMeetingId: meetingId,
    meetingEpoch: 1,
    meetingState: 'listening',
    sourceMode: 'live',
    isMock: false,
    elapsedMs: 12_000,
    lastStatusAtMs: Date.now(),
    awaitingSessionStatus: false,
  });
  useConnectionStore.setState({
    bridgeAvailable: true,
    wsState: 'connected',
    connectionGeneration: 1,
    serverStatus: {
      state: 'listening',
      backend_ready: true,
      ws_connected: true,
      audio_levels: { loopback: 0.1, mic: 0 },
      error: null,
    },
    apiClient: null,
  });
}

describe('M28-FE-005 WrapDialog & MeetingPage integration', () => {
  beforeEach(() => {
    mockFlags.w28Enabled = true;
    mockFlags.watchRelayEnabled = false;
    localStorage.clear();
    useWatchStore.getState().resetAll();
    useSettingsStore.getState().reset();
    useMeetingStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: true,
      wsState: 'connected',
      connectionGeneration: 1,
      serverStatus: {
        state: 'idle',
        backend_ready: true,
        ws_connected: true,
        audio_levels: { loopback: 0, mic: 0 },
        error: null,
      },
      apiClient: null,
      sendControl: vi.fn(),
    });
  });

  it('W28-11-01: shows only gap items (review/unseen), Esc restores focus, and preserves non-empty ask draft', async () => {
    seedActiveWatch(['clear', 'clear', 'review', 'unseen']);
    const onReturnToAsk = vi.fn(() => true);
    const onStop = vi.fn();

    function Harness() {
      const [open, setOpen] = useState(false);
      const triggerRef = useRef<HTMLButtonElement | null>(null);
      return (
        <>
          <button ref={triggerRef} type="button" onClick={() => setOpen(true)}>
            散会核对
          </button>
          <WrapDialog
            open={open}
            onOpenChange={setOpen}
            triggerRef={triggerRef}
            canFillAskDraft={false}
            onReturnToAsk={onReturnToAsk}
            onRequestStopMeeting={onStop}
          />
        </>
      );
    }

    render(<Harness />);
    const trigger = screen.getByRole('button', { name: '散会核对' });
    trigger.focus();
    fireEvent.click(trigger);

    const dialog = screen.getByTestId('w28-wrap-dialog');
    expect(within(dialog).queryByText(/议题 1：/)).not.toBeInTheDocument();
    expect(within(dialog).queryByText(/议题 2：/)).not.toBeInTheDocument();
    expect(within(dialog).getByText(/议题 3：/)).toBeInTheDocument();
    expect(within(dialog).getByText('待核对')).toBeInTheDocument();
    expect(within(dialog).getByText(/议题 4：/)).toBeInTheDocument();
    expect(within(dialog).getByText('未提及')).toBeInTheDocument();
    expect(within(dialog).getByTestId('w28-wrap-draft-preserved-hint')).toBeInTheDocument();

    const returnBtns = within(dialog).getAllByRole('button', { name: '回到追问' });
    expect(returnBtns).toHaveLength(2);
    for (const btn of returnBtns) {
      expect(btn).toBeDisabled();
      fireEvent.click(btn);
    }
    expect(onReturnToAsk).not.toHaveBeenCalled();

    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => {
      expect(screen.queryByTestId('w28-wrap-dialog')).not.toBeInTheDocument();
      expect(document.activeElement).toBe(trigger);
    });
    expect(onStop).not.toHaveBeenCalled();
  });

  it('W28-11-02: handles no-watch, workerError, all-clear cautious copy, and incomplete vs unseen separation', () => {
    const baseProps = {
      open: true,
      onOpenChange: vi.fn(),
      canFillAskDraft: true,
      onReturnToAsk: vi.fn(() => true),
      onRequestStopMeeting: vi.fn(),
    };

    const { rerender } = render(<WrapDialog {...baseProps} />);
    expect(screen.getByText(/未启用本场关注议题/)).toBeInTheDocument();

    act(() => {
      seedActiveWatch(['clear', 'clear']);
    });
    rerender(<WrapDialog {...baseProps} />);
    expect(screen.getByText(/暂无缺口项/)).toBeInTheDocument();
    expect(screen.getByText(/不代表会中其他业务事项均已解决/)).toBeInTheDocument();

    act(() => {
      seedActiveWatch(['clear', 'incomplete', 'unseen']);
    });
    rerender(<WrapDialog {...baseProps} />);
    const dialog = screen.getByTestId('w28-wrap-dialog');
    expect(within(dialog).queryByText(/议题 1：/)).not.toBeInTheDocument();
    expect(within(dialog).getByText(/议题 2：/)).toBeInTheDocument();
    expect(within(dialog).getByText('记录不完整')).toBeInTheDocument();
    expect(within(dialog).getByText(/议题 3：/)).toBeInTheDocument();
    expect(within(dialog).getByText('未提及')).toBeInTheDocument();

    act(() => {
      seedActiveWatch(['review'], { workerError: '分析队列超限' });
    });
    rerender(<WrapDialog {...baseProps} />);
    expect(screen.getByRole('alert')).toHaveTextContent('分析队列超限');
    expect(screen.getByRole('button', { name: '结束会议' })).toBeEnabled();
  });

  it('W28-11-01/03/04: MeetingPage integrates WrapDialog without overwriting draft, auto-sending, or altering stop confirm', async () => {
    const sendControl = vi.fn();
    const askQuestionSpy = vi.fn<typeof useMeetingStore.getState extends () => infer S ? (S extends { askQuestion: infer F } ? F : never) : never>(
      async () => ({ ask_id: 'noop', meeting_id: 'mtg_w28_5', question: '', status: 'done', answer_md: '', citations: [], created_at: '' }) as never,
    );
    seedListeningMeeting('mtg_w28_5');
    seedActiveWatch(['clear', 'review', 'unseen'], { meetingId: 'mtg_w28_5' });
    useMeetingStore.setState({
      askDraft: { question: '用户已有草稿', selectedText: null, segmentId: null },
      askQuestion: askQuestionSpy,
    });
    useConnectionStore.setState({ sendControl });

    render(<MeetingPage isActive />);

    // With non-empty draft: opening WrapDialog shows hint and keeps draft intact
    fireEvent.click(screen.getByTestId('w28-wrap-trigger-btn'));
    const dialog = screen.getByTestId('w28-wrap-dialog');
    expect(within(dialog).getByTestId('w28-wrap-draft-preserved-hint')).toBeInTheDocument();
    const disabledBtns = within(dialog).getAllByRole('button', { name: '回到追问' });
    expect(disabledBtns[0]).toBeDisabled();
    expect(useMeetingStore.getState().askDraft.question).toBe('用户已有草稿');
    expect(askQuestionSpy).not.toHaveBeenCalled();

    // Clear draft -> clicking「回到追问」fills draft ONLY and switches to ask tab (never sends)
    fireEvent.keyDown(window, { key: 'Escape' });
    act(() => {
      useMeetingStore.setState({
        askDraft: { question: '', selectedText: null, segmentId: null },
      });
    });
    fireEvent.click(screen.getByTestId('w28-wrap-trigger-btn'));
    const fillBtns = within(screen.getByTestId('w28-wrap-dialog')).getAllByRole('button', {
      name: '回到追问',
    });
    fireEvent.click(fillBtns[0]!);
    expect(screen.queryByTestId('w28-wrap-dialog')).not.toBeInTheDocument();
    expect(useMeetingStore.getState().askDraft.question).toBe('议题 2：是否已明确结论？');
    expect(askQuestionSpy).not.toHaveBeenCalled();

    // Stop from WrapDialog closes WrapDialog first, then opens existing stop confirmation modal
    fireEvent.click(screen.getByTestId('w28-wrap-trigger-btn'));
    fireEvent.click(within(screen.getByTestId('w28-wrap-dialog')).getByRole('button', { name: '结束会议' }));
    expect(screen.queryByTestId('w28-wrap-dialog')).not.toBeInTheDocument();
    expect(screen.getByTestId('stop-meeting-confirm-modal')).toBeInTheDocument();
    expect(sendControl).not.toHaveBeenCalledWith('stop');

    // Cancel keeps meeting active
    fireEvent.click(screen.getByTestId('cancel-stop-meeting-btn'));
    expect(screen.queryByTestId('stop-meeting-confirm-modal')).not.toBeInTheDocument();
    expect(useMeetingStore.getState().meetingState).toBe('listening');
    expect(sendControl).not.toHaveBeenCalledWith('stop');

    // Existing stop button opens stop modal directly (no WrapDialog)
    const stopBtn = screen.getByTestId('meeting-stop-btn');
    fireEvent.click(stopBtn);
    expect(screen.queryByTestId('w28-wrap-dialog')).not.toBeInTheDocument();
    expect(screen.getByTestId('stop-meeting-confirm-modal')).toBeInTheDocument();

    // Duplicate confirm clicks trigger stop control strictly ONCE
    const confirmBtn = screen.getByTestId('confirm-stop-meeting-btn');
    fireEvent.click(confirmBtn);
    fireEvent.click(confirmBtn);
    const stopCalls = sendControl.mock.calls.filter((call) => call[0] === 'stop');
    expect(stopCalls).toHaveLength(1);
    expect(askQuestionSpy).not.toHaveBeenCalled();
  });

  it('W28-11-01: hides wrap trigger and watch tab completely when W28 build gate is disabled', () => {
    mockFlags.w28Enabled = false;
    seedListeningMeeting('mtg_off');
    render(<MeetingPage isActive />);
    expect(screen.queryByTestId('w28-wrap-trigger-btn')).not.toBeInTheDocument();
    expect(screen.queryByTestId('right-tab-watch')).not.toBeInTheDocument();
    expect(screen.queryByTestId('w28-wrap-dialog')).not.toBeInTheDocument();
  });

  it('W28-11-02: stop remains unblocked and clears active watch under workerError, incomplete gap, and meeting restart', () => {
    mockFlags.w28Enabled = true;
    const sendControl = vi.fn();
    seedListeningMeeting('mtg_err_stop');
    seedActiveWatch(['clear', 'incomplete'], {
      meetingId: 'mtg_err_stop',
      workerError: 'worker_crashed',
    });
    useConnectionStore.setState({ sendControl });

    render(<MeetingPage isActive />);
    fireEvent.click(screen.getByTestId('w28-wrap-trigger-btn'));
    const dialog = screen.getByTestId('w28-wrap-dialog');
    expect(within(dialog).getByRole('alert')).toHaveTextContent('worker_crashed');

    // Stopping through WrapDialog must succeed even when watch worker errored.
    fireEvent.click(within(dialog).getByRole('button', { name: '结束会议' }));
    expect(screen.getByTestId('stop-meeting-confirm-modal')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('confirm-stop-meeting-btn'));
    expect(sendControl.mock.calls.filter((call) => call[0] === 'stop')).toHaveLength(1);

    // Drive real application idle status callback (instead of manually calling resetAll()).
    act(() => {
      expect(useWatchStore.getState().active).not.toBeNull();
      expect(typeof observe.tap?.onStatus).toBe('function');
      useMeetingStore.setState({ meetingId: null, meetingState: 'idle' });
      observe.tap!.onStatus!({ state: 'idle', meeting_id: null, source_mode: 'live', is_mock: false });
    });
    expect(useWatchStore.getState().active).toBeNull();
  });
});
