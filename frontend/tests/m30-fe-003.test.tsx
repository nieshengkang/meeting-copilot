/**
 * Wave 30 Batch III frontend tests for M30-FE-003 (`W30-05-01` .. `W30-05-04`).
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import {
  buildStudySourceUtteranceKey,
  resolveBookmarkedStudySources,
  SKIPPED_EMPTY_UTTERANCES_MESSAGE,
  type StudySourceUtterance,
} from '../src/agent/bookmarkAdapter';
import { StudySources } from '../src/agent/StudySources';
import type { LineageLoadedMeeting } from '../src/agent/topicScope';
import {
  BOOKMARKED_SEGMENTS_STORAGE_KEY,
  useMeetingStore,
} from '../src/stores/meetingStore';
import type { MeetingSegment, MeetingUtterance } from '../src/types/contract';

function makeUtt(
  meetingId: string,
  utteranceId: string,
  text: string,
  startMs = 0,
  speaker = '发言人A',
): MeetingUtterance {
  return {
    utterance_id: utteranceId,
    meeting_id: meetingId,
    speaker_id: 'spk-a',
    speaker_name: speaker,
    speaker_color: '#0f766e',
    channel: 'loopback',
    text,
    start_ms: startMs,
    end_ms: startMs + 1500,
  };
}

function makeSegment(
  meetingId: string,
  segmentId: string,
  utteranceIds: string[],
  isMerged = false,
  seqNum = 1,
): MeetingSegment {
  return {
    segment_id: segmentId,
    meeting_id: meetingId,
    seq_num: seqNum,
    speaker_id: 'spk-a',
    speaker_name: '发言人A',
    speaker_color: '#0f766e',
    start_ms: 0,
    end_ms: 3000,
    raw_text: '合并段原文摘要',
    utterance_ids: utteranceIds,
    is_merged: isMerged,
    status: 'done',
    explanation: null,
  };
}

function makeLoadedMeeting(
  id: string,
  title: string,
  startedAt: string,
  utterances: MeetingUtterance[],
): LineageLoadedMeeting {
  return {
    meeting: {
      id,
      title,
      started_at: startedAt,
      ended_at: startedAt,
      status: 'ended',
      source_mode: 'live',
      duration_s: 1800,
      speaker_count: 1,
      segment_count: 1,
      utterance_count: utterances.length,
      has_summary: false,
      offset: 0,
    },
    utterances,
    utf16: utterances.reduce((sum, u) => sum + u.text.length, 0),
  };
}

function snapshotStorage(): string {
  const keys: string[] = [];
  for (let i = 0; i < window.localStorage.length; i += 1) {
    const k = window.localStorage.key(i);
    if (k !== null) keys.push(k);
  }
  keys.sort();
  return JSON.stringify(keys.map((k) => [k, window.localStorage.getItem(k)]));
}

beforeEach(() => {
  window.localStorage.clear();
  useMeetingStore.setState({ bookmarkedSegmentIds: {} });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('M30-FE-003 read-only bookmark 3-way intersection and StudySources', () => {
  it('W30-05-01: intersects selected meetings only, ignores 50 orphan bookmarks with 0 extra reads, and isolates same-title meetings', async () => {
    const mA = makeLoadedMeeting('m-same-a', '订单评审周会', '2026-12-21T09:00:00.000Z', [
      makeUtt('m-same-a', 'ua-1', '甲会：普通订单付款时限 30 分钟。', 1000, '张三'),
    ]);
    const mB = makeLoadedMeeting('m-same-b', '订单评审周会', '2026-12-28T09:00:00.000Z', [
      makeUtt('m-same-b', 'ub-1', '乙会：秒杀订单付款时限 15 分钟。', 2000, '李四'),
    ]);

    const bookmarks: Record<string, boolean> = {
      'seg-a-1': true,
      'seg-b-1': true,
    };
    for (let i = 1; i <= 50; i += 1) {
      bookmarks[`orphan-seg-${i}`] = true;
    }

    const fetchedIds: string[] = [];
    const fetchSegments = vi.fn(async (meetingId: string) => {
      fetchedIds.push(meetingId);
      if (meetingId === 'm-same-a') {
        return [
          makeSegment('m-same-a', 'seg-a-1', ['ua-1']),
          // Spoofed meeting_id must be dropped by strict identity guard.
          makeSegment('m-same-b', 'seg-b-1', ['ub-1']),
        ];
      }
      if (meetingId === 'm-same-b') {
        return [makeSegment('m-same-b', 'seg-b-1', ['ub-1'])];
      }
      return [];
    });

    const result = await resolveBookmarkedStudySources({
      selectedMeetings: [mA, mB],
      bookmarkedSegmentIds: bookmarks,
      fetchMeetingSegments: fetchSegments,
    });

    expect(fetchedIds).toEqual(['m-same-a', 'm-same-b']);
    expect(fetchSegments).toHaveBeenCalledTimes(2);
    expect(result.orphanCount).toBe(50);
    expect(result.items).toHaveLength(2);
    expect(result.items[0]!.meetingId).toBe('m-same-a');
    expect(result.items[0]!.requiresExplicitPick).toBe(false);
    expect(result.items[0]!.autoSelectedUtterance?.utteranceId).toBe('ua-1');
    expect(result.items[0]!.matchedUtterances[0]!.utteranceId).toBe('ua-1');
    expect(result.items[1]!.meetingId).toBe('m-same-b');
    expect(result.items[1]!.requiresExplicitPick).toBe(false);
    expect(result.items[1]!.autoSelectedUtterance?.utteranceId).toBe('ub-1');
    expect(result.items[1]!.matchedUtterances[0]!.utteranceId).toBe('ub-1');
  });

  it('W30-05-02: skips empty/unmatched/non-final utterance_ids and requires explicit pick on merged or multi-utterance segments', async () => {
    const meeting = makeLoadedMeeting('m-1', '合并段测试会', '2026-12-28T09:00:00.000Z', [
      makeUtt('m-1', 'u-1', '支付回调延迟时先查支付状态再关单。', 1000, '张三'),
      makeUtt('m-1', 'u-2', '关单成功后再释放锁定库存。', 2000, '李四'),
      { ...makeUtt('m-1', 'u-partial', '未定稿临时识别文本', 2500, '李四'), is_final: false } as MeetingUtterance,
    ]);

    window.localStorage.setItem(
      BOOKMARKED_SEGMENTS_STORAGE_KEY,
      JSON.stringify({
        'seg-empty': true,
        'seg-nonfinal': true,
        'seg-missing': true,
        'seg-merged': true,
        'seg-multi': true,
      }),
    );
    useMeetingStore.setState({
      bookmarkedSegmentIds: {
        'seg-empty': true,
        'seg-nonfinal': true,
        'seg-missing': true,
        'seg-merged': true,
        'seg-multi': true,
      },
    });

    const fetchSegments = vi.fn(async () => [
      makeSegment('m-1', 'seg-empty', [], false, 1),
      makeSegment('m-1', 'seg-nonfinal', ['u-partial'], false, 2),
      makeSegment('m-1', 'seg-missing', ['u-missing'], false, 3),
      // is_merged=true even with 1 utterance still requires explicit pick (L-2 hardening).
      makeSegment('m-1', 'seg-merged', ['u-1'], true, 4),
      // is_merged=false with 2 matched utterances also requires explicit pick.
      makeSegment('m-1', 'seg-multi', ['u-1', 'u-2'], false, 5),
    ]);

    const onSelect = vi.fn<(u: StudySourceUtterance | null) => void>();
    render(
      <StudySources
        selectedMeetings={[meeting]}
        fetchMeetingSegments={fetchSegments}
        onSelectStudyUtterance={onSelect}
      />,
    );

    await waitFor(() => {
      expect(screen.getByTestId('w30-study-skip-m-1-seg-empty')).toBeTruthy();
    });
    expect(screen.getByTestId('w30-study-skip-m-1-seg-empty').textContent).toContain(
      SKIPPED_EMPTY_UTTERANCES_MESSAGE,
    );
    expect(screen.getByTestId('w30-study-skip-m-1-seg-nonfinal').textContent).toContain(
      SKIPPED_EMPTY_UTTERANCES_MESSAGE,
    );
    expect(screen.getByTestId('w30-study-skip-m-1-seg-missing').textContent).toContain(
      SKIPPED_EMPTY_UTTERANCES_MESSAGE,
    );

    expect(
      screen.getByTestId('w30-study-item-m-1-seg-merged').getAttribute('data-requires-explicit-pick'),
    ).toBe('true');
    expect(
      screen.getByTestId('w30-study-item-m-1-seg-multi').getAttribute('data-requires-explicit-pick'),
    ).toBe('true');

    // Never auto-select `[0]` on merged/multi-utterance segments!
    expect(onSelect.mock.calls.every(([val]) => val === null)).toBe(true);

    // Clicking the second utterance explicitly emits exact (meeting_id, segment_id, utterance_id).
    fireEvent.click(screen.getByTestId('w30-pick-utt-m-1-seg-multi-u-2'));
    const lastCall = onSelect.mock.calls.at(-1)?.[0];
    expect(lastCall?.meetingId).toBe('m-1');
    expect(lastCall?.segmentId).toBe('seg-multi');
    expect(lastCall?.utteranceId).toBe('u-2');
  });

  it('W30-05-03: same-window store change, cross-window StorageEvent, and scope/topic change immediately invalidate and abort', async () => {
    const meeting = makeLoadedMeeting('m-1', '失效测试会', '2026-12-28T09:00:00.000Z', [
      makeUtt('m-1', 'u-1', '支付回调延迟处理方案。', 1000, '张三'),
    ]);

    useMeetingStore.setState({ bookmarkedSegmentIds: { 'seg-1': true } });
    const fetchSegments = vi.fn(async () => [makeSegment('m-1', 'seg-1', ['u-1'])]);
    const onSelect = vi.fn<(u: StudySourceUtterance | null) => void>();

    const { rerender } = render(
      <StudySources
        selectedMeetings={[meeting]}
        topic="支付回调"
        fetchMeetingSegments={fetchSegments}
        onSelectStudyUtterance={onSelect}
      />,
    );

    await waitFor(() => {
      expect(screen.getByTestId('w30-pick-utt-m-1-seg-1-u-1')).toBeTruthy();
    });
    fireEvent.click(screen.getByTestId('w30-pick-utt-m-1-seg-1-u-1'));
    expect(onSelect.mock.calls.at(-1)?.[0]?.utteranceId).toBe('u-1');

    // 1) Same-window bookmark removal clears entry and resets active selection immediately.
    act(() => {
      useMeetingStore.setState({ bookmarkedSegmentIds: {} });
    });
    await waitFor(() => {
      expect(screen.queryByTestId('w30-study-item-m-1-seg-1')).toBeNull();
    });
    expect(onSelect.mock.calls.at(-1)?.[0]).toBeNull();

    // Restore bookmark and test cross-window StorageEvent.
    window.localStorage.setItem(BOOKMARKED_SEGMENTS_STORAGE_KEY, JSON.stringify({ 'seg-1': true }));
    act(() => {
      useMeetingStore.setState({ bookmarkedSegmentIds: { 'seg-1': true } });
    });
    await waitFor(() => {
      expect(screen.getByTestId('w30-pick-utt-m-1-seg-1-u-1')).toBeTruthy();
    });
    fireEvent.click(screen.getByTestId('w30-pick-utt-m-1-seg-1-u-1'));

    window.localStorage.setItem(BOOKMARKED_SEGMENTS_STORAGE_KEY, JSON.stringify({}));
    act(() => {
      window.dispatchEvent(
        new StorageEvent('storage', {
          key: BOOKMARKED_SEGMENTS_STORAGE_KEY,
          newValue: JSON.stringify({}),
        }),
      );
    });
    await waitFor(() => {
      expect(screen.queryByTestId('w30-study-item-m-1-seg-1')).toBeNull();
    });
    expect(onSelect.mock.calls.at(-1)?.[0]).toBeNull();

    // 3) Abort in-flight `/segments` on meeting deletion / topic switch.
    let capturedSignal: AbortSignal | undefined;
    const pendingFetch = vi.fn(
      (_meetingId: string, signal?: AbortSignal) =>
        new Promise<MeetingSegment[]>((resolve) => {
          capturedSignal = signal;
          setTimeout(() => resolve([makeSegment('m-1', 'seg-1', ['u-1'])]), 5000);
        }),
    );

    window.localStorage.setItem(BOOKMARKED_SEGMENTS_STORAGE_KEY, JSON.stringify({ 'seg-1': true }));
    act(() => {
      useMeetingStore.setState({ bookmarkedSegmentIds: { 'seg-1': true } });
    });

    rerender(
      <StudySources
        selectedMeetings={[meeting]}
        topic="库存锁定"
        fetchMeetingSegments={pendingFetch}
        onSelectStudyUtterance={onSelect}
      />,
    );

    await waitFor(() => {
      expect(capturedSignal).toBeDefined();
    });
    expect(capturedSignal!.aborted).toBe(false);

    rerender(
      <StudySources
        selectedMeetings={[]}
        topic="库存锁定"
        fetchMeetingSegments={pendingFetch}
        onSelectStudyUtterance={onSelect}
      />,
    );
    expect(capturedSignal!.aborted).toBe(true);
    expect(onSelect.mock.calls.at(-1)?.[0]).toBeNull();

    // 4) Cross-window StorageEvent with key === null (full storage clear) invalidates immediately.
    window.localStorage.setItem(BOOKMARKED_SEGMENTS_STORAGE_KEY, JSON.stringify({ 'seg-1': true }));
    act(() => {
      useMeetingStore.setState({ bookmarkedSegmentIds: { 'seg-1': true } });
    });
    rerender(
      <StudySources
        selectedMeetings={[meeting]}
        topic="库存锁定"
        fetchMeetingSegments={fetchSegments}
        onSelectStudyUtterance={onSelect}
      />,
    );
    await waitFor(() => {
      expect(screen.getByTestId('w30-pick-utt-m-1-seg-1-u-1')).toBeTruthy();
    });
    fireEvent.click(screen.getByTestId('w30-pick-utt-m-1-seg-1-u-1'));
    window.localStorage.clear();
    act(() => {
      window.dispatchEvent(new StorageEvent('storage', { key: null }));
    });
    await waitFor(() => {
      expect(screen.queryByTestId('w30-study-item-m-1-seg-1')).toBeNull();
    });
    expect(onSelect.mock.calls.at(-1)?.[0]).toBeNull();

    // 5) Topic-only switch (same selectedMeetings) aborts in-flight `/segments`.
    let topicSignal: AbortSignal | undefined;
    const topicFetch = vi.fn(
      (_meetingId: string, signal?: AbortSignal) =>
        new Promise<MeetingSegment[]>((resolve) => {
          topicSignal = signal;
          setTimeout(() => resolve([makeSegment('m-1', 'seg-1', ['u-1'])]), 5000);
        }),
    );
    window.localStorage.setItem(BOOKMARKED_SEGMENTS_STORAGE_KEY, JSON.stringify({ 'seg-1': true }));
    act(() => {
      useMeetingStore.setState({ bookmarkedSegmentIds: { 'seg-1': true } });
    });
    rerender(
      <StudySources
        selectedMeetings={[meeting]}
        topic="主题A"
        fetchMeetingSegments={topicFetch}
        onSelectStudyUtterance={onSelect}
      />,
    );
    await waitFor(() => {
      expect(topicSignal).toBeDefined();
    });
    const firstTopicSignal = topicSignal!;
    rerender(
      <StudySources
        selectedMeetings={[meeting]}
        topic="主题B"
        fetchMeetingSegments={topicFetch}
        onSelectStudyUtterance={onSelect}
      />,
    );
    expect(firstTopicSignal.aborted).toBe(true);
    expect(topicSignal!.aborted).toBe(false);
  });

  it('Round 1 review regressions (#5/#9): inline fetch prop does not refetch, same-count utterance replacement invalidates, and late resolve keeps newer selectedUtteranceKey', async () => {
    const meetingV1 = makeLoadedMeeting('m-1', '竞态测试会', '2026-12-28T09:00:00.000Z', [
      makeUtt('m-1', 'u-1', '原句版本一。', 1000, '张三'),
      makeUtt('m-1', 'u-2', '原句版本二。', 2000, '李四'),
    ]);
    useMeetingStore.setState({ bookmarkedSegmentIds: { 'seg-1': true } });

    const calls: string[] = [];
    let resolveDelayed: ((segs: MeetingSegment[]) => void) | null = null;
    const delayedFetch = (meetingId: string) => {
      calls.push(meetingId);
      return new Promise<MeetingSegment[]>((resolve) => {
        resolveDelayed = resolve;
      });
    };

    const onSelect = vi.fn<(u: StudySourceUtterance | null) => void>();
    const { rerender } = render(
      <StudySources
        selectedMeetings={[meetingV1]}
        topic="秒杀"
        selectedUtteranceKey={buildStudySourceUtteranceKey('m-1', 'seg-old', 'u-old')}
        fetchMeetingSegments={(id) => delayedFetch(id)}
        onSelectStudyUtterance={onSelect}
      />,
    );
    await waitFor(() => {
      expect(calls).toHaveLength(1);
    });
    // Initial invalid `u-old` key is cleared cleanly; now test preserving newer `u-2` pick.
    onSelect.mockClear();

    // Re-render with a NEW inline arrow prop AND a NEW selectedUtteranceKey (`u-2`) while request is in-flight (#5/#9).
    rerender(
      <StudySources
        selectedMeetings={[meetingV1]}
        topic="秒杀"
        selectedUtteranceKey={buildStudySourceUtteranceKey('m-1', 'seg-1', 'u-2')}
        fetchMeetingSegments={(id) => delayedFetch(id)}
        onSelectStudyUtterance={onSelect}
      />,
    );
    // Must NOT abort and re-fetch just because inline function identity changed (#9).
    expect(calls).toHaveLength(1);

    act(() => {
      resolveDelayed?.([makeSegment('m-1', 'seg-1', ['u-1', 'u-2'])]);
    });
    await waitFor(() => {
      expect(screen.getByTestId('w30-pick-utt-m-1-seg-1-u-2')).toBeTruthy();
    });
    // Late `.then()` checked the latest ref (`u-2`), so it must NOT emit null (#5).
    expect(onSelect).not.toHaveBeenCalledWith(null);

    // Replace utterance in-place keeping `utterances.length === 2` -> scopeSignature changes & resets selection (#5).
    const meetingV2 = makeLoadedMeeting('m-1', '竞态测试会', '2026-12-28T09:00:00.000Z', [
      makeUtt('m-1', 'u-1', '原句版本一。', 1000, '张三'),
      makeUtt('m-1', 'u-2-replaced', '已被替换的发言。', 2000, '李四'),
    ]);
    rerender(
      <StudySources
        selectedMeetings={[meetingV2]}
        topic="秒杀"
        selectedUtteranceKey={buildStudySourceUtteranceKey('m-1', 'seg-1', 'u-2')}
        fetchMeetingSegments={async () => [makeSegment('m-1', 'seg-1', ['u-1', 'u-2-replaced'])]}
        onSelectStudyUtterance={onSelect}
      />,
    );
    await waitFor(() => {
      expect(onSelect).toHaveBeenCalledWith(null);
    });
  });

  it('W30-05-04: localStorage keys and values remain byte-for-byte identical with zero writes', async () => {
    window.localStorage.setItem(
      BOOKMARKED_SEGMENTS_STORAGE_KEY,
      JSON.stringify({ 'seg-1': true, 'orphan-1': true }),
    );
    window.localStorage.setItem('other.existing.key', 'keep-me');
    const before = snapshotStorage();

    // Spy AFTER fixture setup.
    const setItemSpy = vi.spyOn(Storage.prototype, 'setItem');
    const removeItemSpy = vi.spyOn(Storage.prototype, 'removeItem');
    const clearSpy = vi.spyOn(Storage.prototype, 'clear');

    useMeetingStore.setState({
      bookmarkedSegmentIds: { 'seg-1': true, 'orphan-1': true },
    });

    const meeting = makeLoadedMeeting('m-1', '只读不变量测试会', '2026-12-28T09:00:00.000Z', [
      makeUtt('m-1', 'u-1', '适用范围：本次秒杀订单付款时限 15 分钟。', 1000, '张三'),
    ]);
    const fetchSegments = vi.fn(async () => [makeSegment('m-1', 'seg-1', ['u-1'])]);

    const { rerender, unmount } = render(
      <StudySources
        selectedMeetings={[meeting]}
        topic="秒杀"
        fetchMeetingSegments={fetchSegments}
      />,
    );

    await waitFor(() => {
      expect(screen.getByTestId('w30-pick-utt-m-1-seg-1-u-1')).toBeTruthy();
    });
    fireEvent.click(screen.getByTestId('w30-pick-utt-m-1-seg-1-u-1'));
    rerender(
      <StudySources
        selectedMeetings={[meeting]}
        topic="付款"
        fetchMeetingSegments={fetchSegments}
      />,
    );
    unmount();

    expect(setItemSpy).not.toHaveBeenCalled();
    expect(removeItemSpy).not.toHaveBeenCalled();
    expect(clearSpy).not.toHaveBeenCalled();
    expect(snapshotStorage()).toBe(before);
    expect(window.localStorage.getItem('quiz_score')).toBeNull();
    expect(window.localStorage.getItem('learning_profile')).toBeNull();
  });
});
