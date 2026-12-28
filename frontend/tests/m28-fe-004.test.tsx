/**
 * Wave 28 Batch III tests — M28-FE-004 TrackingPanel & TranscriptPanel exact UTF-16 highlight.
 *
 * Covers W28-10-01, W28-10-04, W28-10-05:
 * - Filter counts always reflect full topic list (4 filters)
 * - Exact UTF-16 highlight matches only exact utterance_id + text; never guesses neighbor or splits surrogate pairs
 * - Bookmark-proposed add topic never auto-copies raw_text & deduplicates by segmentId/question
 * - Disabled watch relay leaves watchChannel completely inert
 */

import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { TrackingPanel } from '../src/agent/TrackingPanel';
import { createMainWatchPublisher } from '../src/agent/watchChannel';
import { useWatchStore } from '../src/agent/watchStore';
import { TranscriptPanel } from '../src/components/meeting/TranscriptPanel';
import { TooltipProvider } from '../src/components/ui';
import type { MeetingUtterance } from '../src/types/contract';

beforeEach(() => {
  useWatchStore.getState().resetAll();
});

function seedActiveMeeting() {
  useWatchStore.getState().armTopics({
    topics: [
      { question: '秒杀订单付款时限是否调整为 15 分钟？', sourceKind: 'prepared' },
      { question: '普通订单是否仍保持 30 分钟付款时限？', sourceKind: 'prepared' },
      { question: '支付结果未知或回调未到时如何处理？', sourceKind: 'prepared' },
      { question: '活动前已下单的存量订单如何过渡？', sourceKind: 'prepared' },
    ],
    includeSelf: true,
    nowMs: 1000,
  });
  useWatchStore.getState().noteControlStart({ connectionGeneration: 1, idleMeetingEpoch: 0, nowMs: 1100 });
  useWatchStore.getState().bindFromStatus({
    statusState: 'listening',
    meetingId: 'mtg_1',
    sourceMode: 'live',
    isMock: false,
    activeMeetingId: 'mtg_1',
    storeMeetingId: 'mtg_1',
    meetingEpoch: 1,
    connectionGeneration: 1,
    awaitingSessionStatus: false,
    nowMs: 1200,
  });
  const active = useWatchStore.getState().active!;
  const [t1, t2, t3, t4] = active.topics;
  useWatchStore.getState().applyWorkerProjection({
    watchId: active.watchId,
    meetingEpoch: 1,
    policyGeneration: 1,
    inputVersion: 1,
    projections: {
      [t1!.topicId]: { topicId: t1!.topicId, state: 'clear', refs: [] },
      [t2!.topicId]: { topicId: t2!.topicId, state: 'clear', refs: [] },
      [t3!.topicId]: {
        topicId: t3!.topicId,
        state: 'review',
        refs: [
          {
            channel: 'loopback',
            utterance_id: 'utt_1',
            rev: 1,
            start_ms: 1000,
            end_ms: 2000,
            from16: 0,
            to16: 6,
          },
        ],
      },
      [t4!.topicId]: { topicId: t4!.topicId, state: 'unseen', refs: [] },
    },
    counts: { clear: 2, review: 1, unseen: 1, incomplete: 0 },
    coverageGap: false,
  });
}

describe('M28-FE-004 TrackingPanel & TranscriptPanel highlight', () => {
  it('W28-10-05: shows full counts regardless of active filter and supports disabled relay', async () => {
    seedActiveMeeting();
    const pub = createMainWatchPublisher(null);
    expect(await pub.bind('mtg_1', '1'.repeat(32))).toBeNull();

    render(<TrackingPanel />);
    expect(screen.getByRole('button', { name: '全部 4' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '已明确 2' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '待核对 1' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '未提及 1' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '记录不完整 0' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '待核对 1' }));
    expect(screen.getByText('支付结果未知或回调未到时如何处理？')).toBeTruthy();
    expect(screen.queryByText('秒杀订单付款时限是否调整为 15 分钟？')).toBeNull();
    // Counts remain full list!
    expect(screen.getByRole('button', { name: '已明确 2' })).toBeTruthy();
  });

  it('W28-10-01: bookmark-proposed add requires explicit input and deduplicates by segmentId', () => {
    seedActiveMeeting();
    const onClearProposal = vi.fn();
    render(<TrackingPanel proposedSegmentId="seg_99" onClearProposal={onClearProposal} />);

    const input = screen.getByLabelText('新增本场关注问题');
    expect((input as HTMLInputElement).value).toBe(''); // never auto-copies raw text
    fireEvent.change(input, { target: { value: '补核回调超时阈值？' } });
    fireEvent.click(screen.getByRole('button', { name: '加入' }));
    expect(onClearProposal).toHaveBeenCalledTimes(1);
    expect(useWatchStore.getState().active?.topics).toHaveLength(5);

    // Repeating same segmentId does NOT duplicate
    const dup = useWatchStore.getState().addMidMeetingTopic({
      question: '另一个描述？',
      sourceKind: 'marked',
      sourceSegmentId: 'seg_99',
    });
    expect(dup.ok).toBe(true);
    expect(useWatchStore.getState().active?.topics).toHaveLength(5);
  });

  it('W28-10-04: highlights exact UTF-16 span only when utterance_id and text match identically', () => {
    const utterances: MeetingUtterance[] = [
      {
        utterance_id: 'u_1',
        meeting_id: 'mtg_1',
        speaker_id: 's_1',
        speaker_name: '林晓',
        speaker_color: '#14B8A6',
        channel: 'loopback',
        text: '相同文本在这里',
        start_ms: 1000,
        end_ms: 2000,
      },
      {
        utterance_id: 'u_2',
        meeting_id: 'mtg_1',
        speaker_id: 's_1',
        speaker_name: '林晓',
        speaker_color: '#14B8A6',
        channel: 'loopback',
        text: '相同文本在这里',
        start_ms: 3000,
        end_ms: 4000,
      },
    ];

    const { rerender } = render(
      <TooltipProvider>
        <TranscriptPanel
          utterances={utterances}
          partialsByChannel={{}}
          asrStatus={{ loopback: 'ready', mic: 'idle' }}
          loadingHistory={false}
          renamingSpeakerId={null}
          canRenameSpeaker={false}
          onRenameSpeaker={async () => {}}
          watchHighlight={{ utteranceId: 'u_2', from16: 0, to16: 4, text: '相同文本在这里' }}
        />
      </TooltipProvider>,
    );

    const marks = screen.getAllByTestId('w28-watch-highlight');
    expect(marks).toHaveLength(1);
    expect(marks[0]!.textContent).toBe('相同文本');
    expect(marks[0]!.closest('[data-testid="utterance-u_2"]')).toBeTruthy();

    // Changed text invalidates highlight cleanly (never guesses neighbor)
    rerender(
      <TooltipProvider>
        <TranscriptPanel
          utterances={utterances}
          partialsByChannel={{}}
          asrStatus={{ loopback: 'ready', mic: 'idle' }}
          loadingHistory={false}
          renamingSpeakerId={null}
          canRenameSpeaker={false}
          onRenameSpeaker={async () => {}}
          watchHighlight={{ utteranceId: 'u_2', from16: 0, to16: 4, text: '已变更的文本' }}
        />
      </TooltipProvider>,
    );
    expect(screen.queryByTestId('w28-watch-highlight')).toBeNull();

    // M2: mismatched channel never highlights even when utterance_id and text match
    rerender(
      <TooltipProvider>
        <TranscriptPanel
          utterances={utterances}
          partialsByChannel={{}}
          asrStatus={{ loopback: 'ready', mic: 'idle' }}
          loadingHistory={false}
          renamingSpeakerId={null}
          canRenameSpeaker={false}
          onRenameSpeaker={async () => {}}
          watchHighlight={{ channel: 'mic', utteranceId: 'u_2', from16: 0, to16: 4, text: '相同文本在这里' }}
        />
      </TooltipProvider>,
    );
    expect(screen.queryByTestId('w28-watch-highlight')).toBeNull();
  });

  it('M1: createMainWatchPublisher releases orphaned binding if cleared while bind is in flight', async () => {
    let resolveBind!: (val: { ok: true; value: { binding: string } }) => void;
    const clearSpy = vi.fn(async () => ({ ok: true as const, value: {} as Record<string, never> }));
    const pub = createMainWatchPublisher({
      bind: () => new Promise((resolve) => { resolveBind = resolve; }),
      join: vi.fn(),
      publish: vi.fn(),
      sendIntent: vi.fn(),
      clear: clearSpy,
      onEvent: () => () => {},
    });

    const bindPromise = pub.bind('mtg_1', 'watch_1');
    await pub.clear();
    resolveBind({ ok: true, value: { binding: 'orphan_binding_1' } });
    const result = await bindPromise;

    expect(result).toBeNull();
    expect(clearSpy).toHaveBeenCalledWith({ binding: 'orphan_binding_1' });
  });
});
