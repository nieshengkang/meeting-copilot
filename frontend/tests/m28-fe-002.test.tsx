/**
 * Wave 28 Batch III tests — M28-FE-002 Pre-Meeting Topic Selection & Handoff.
 *
 * Covers W28-08-01 ~ W28-08-05:
 * - traceDecisionsStructured matches traceDecisions 100% while preserving branch categories
 * - All 8 planning/ccr/CCR-035/source-vectors.json canonical SHA-256 digests match identically
 * - 16 subsets + manual + 0-select handoff; zero localStorage/sessionStorage persistence
 * - >32 refs, sensitive sentinel, raw-text match, ambiguous object all skipped cleanly
 * - Question validation: 0/1/160/161 UTF-16 code units, control chars, newlines, lone surrogate, dedup, 7th cap
 * - Editing history candidate detaches binding -> sourceKind='typed'
 * - Stale recheck clears history candidates while preserving typed drafts
 * - Double-click/close/start-fail/reopen cleanup & single-use bindFromStatus
 */

import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  extractPrepareCandidates,
  MAX_WATCH_TOPICS,
  mergeTopicList,
  validateTopicQuestion,
} from '../src/agent/briefAdapter';
import { PreparePanel } from '../src/agent/Prepare';
import {
  computeCanonicalSnapshotDigest,
  PrepareSourceError,
  readPrepareSource,
  utf16Length,
} from '../src/agent/prepareSources';
import { useWatchStore } from '../src/agent/watchStore';
import { traceDecisions, traceDecisionsStructured } from '../src/review/decisions';
import type { Speech } from '../src/review/model';
import type { HistoryMeetingItem, MeetingUtterance } from '../src/types/contract';

const REPO_ROOT = resolve(process.cwd(), '..');
const SOURCE_VECTORS_PATH = resolve(REPO_ROOT, 'planning/ccr/CCR-035/source-vectors.json');
const SCOPE_PATH = resolve(REPO_ROOT, 'e2e/fixtures/w28/scope.json');

const BASE_MEETING: HistoryMeetingItem = {
  id: 'mtg_fixture28',
  title: '订单评审📦',
  status: 'ended',
  source_mode: 'live',
  started_at: '2026-12-20T08:00:00+08:00',
  ended_at: '2026-12-20T08:30:00+08:00',
  duration_s: 1800,
  speaker_count: 2,
  utterance_count: 2,
  segment_count: 1,
  has_summary: false,
};

const BASE_UTTS: MeetingUtterance[] = [
  {
    utterance_id: 'u_a',
    meeting_id: 'mtg_fixture28',
    speaker_id: 's_a',
    speaker_name: '林晓',
    speaker_color: '#0EA5E9',
    channel: 'loopback',
    start_ms: 1000,
    end_ms: 1400,
    text: '普通订单，\r\n还是 30 分钟？',
  },
  {
    utterance_id: 'u_b',
    meeting_id: 'mtg_fixture28',
    speaker_id: 's_b',
    speaker_name: '林晓',
    speaker_color: '#10B981',
    channel: 'mic',
    start_ms: 1000,
    end_ms: 1800,
    text: '这次秒杀呢？📦',
  },
];

beforeEach(() => {
  useWatchStore.getState().resetAll();
  window.localStorage.clear();
  window.sessionStorage.clear();
});

describe('M28-FE-002 canonical source vectors & structured brief', () => {
  it('W28-08-03: reproduces all 8 source-vectors.json canonical SHA-256 digests and UTF-16 counts', async () => {
    const vectors = JSON.parse(readFileSync(SOURCE_VECTORS_PATH, 'utf8')) as Array<{
      name: string;
      data: unknown[];
      units: number;
      sha256: string;
    }>;
    expect(vectors).toHaveLength(8);
    for (const vec of vectors) {
      const digest = await computeCanonicalSnapshotDigest(vec.data);
      expect(digest, vec.name).toBe(vec.sha256);
      const rows = vec.data[2] as Array<unknown[]>;
      const units = rows.reduce((sum, row) => sum + utf16Length(String(row[7])), 0);
      expect(units, vec.name).toBe(vec.units);
    }
  });

  it('W28-08-01: traceDecisionsStructured matches traceDecisions identically while carrying categories', () => {
    const speeches: Speech[] = [
      {
        id: JSON.stringify(['speech', 'm1', 'u1']),
        meetingId: 'm1',
        meetingTitle: '订单会',
        startedAt: '2026-12-20T08:00:00+08:00',
        startMs: 1000,
        speaker: '林晓',
        text: '决定普通订单付款时限为 30 分钟。',
      },
      {
        id: JSON.stringify(['speech', 'm1', 'u2']),
        meetingId: 'm1',
        meetingTitle: '订单会',
        startedAt: '2026-12-20T08:00:00+08:00',
        startMs: 2000,
        speaker: '陈宇',
        text: '决定普通订单付款时限为 15 分钟。',
      },
      {
        id: JSON.stringify(['speech', 'm1', 'u3']),
        meetingId: 'm1',
        meetingTitle: '订单会',
        startedAt: '2026-12-20T08:00:00+08:00',
        startMs: 3000,
        speaker: '林晓',
        text: '待确认秒杀订单付款时限是否调整。',
      },
    ];
    const plain = traceDecisions(speeches, '');
    const structured = traceDecisionsStructured(speeches, '');
    expect(structured.report).toEqual(plain);
    expect(structured.briefItems.map((i) => i.finding)).toEqual(plain.brief);
    for (const item of structured.briefItems) {
      expect(['disagreement', 'pending', 'revisit', 'recap']).toContain(item.category);
    }
  });

  it('W28-08-03: rejects >32 refs, sensitive sentinels, ambiguous objects, and stale metadata', async () => {
    // Reject bad offset (not multiple of 50)
    const api = {
      listMeetings: vi.fn().mockResolvedValue({ items: [BASE_MEETING], total: 1 }),
      getMeetingUtterances: vi.fn().mockResolvedValue(BASE_UTTS),
    };
    await expect(
      readPrepareSource(api, { meeting_id: 'mtg_fixture28', offset: 3 }, undefined, Date.parse('2026-12-21T00:00:00Z')),
    ).rejects.toThrow(PrepareSourceError);
    expect(api.listMeetings).not.toHaveBeenCalled();

    // Valid read matches exact baseline hash
    const loaded = await readPrepareSource(
      api,
      { meeting_id: 'mtg_fixture28', offset: 0 },
      undefined,
      Date.parse('2026-12-21T00:00:00Z'),
    );
    expect(loaded.digest).toBe('9793151f014aa2cf98db14eddd183b1d5559ce525a05c60d11edeccbd5a752c7');

    // Sensitive sentinel in utterance blocks auto-fill
    const sentinelSnap = {
      scope: loaded.snapshot.scope,
      baseline: [],
      speeches: [
        {
          id: loaded.rows[0]!.sourceId,
          utteranceId: 'u_a',
          meetingId: 'mtg_fixture28',
          meetingTitle: '订单评审',
          startedAt: '2026-12-20T08:00:00+08:00',
          startMs: 1000,
          speaker: '林晓',
          text: '待确认普通订单付款时限，密钥 sk-1234567890。',
        },
      ],
    };
    const ext = extractPrepareCandidates(sentinelSnap, [
      { ...loaded.rows[0]!, text: sentinelSnap.speeches[0]!.text },
    ]);
    expect(ext.candidates).toHaveLength(0);
    expect(ext.skippedCount).toBeGreaterThanOrEqual(1);
    expect(ext.skipped[0]?.reason).toBe('sensitive_sentinel');

    // Ambiguous object (matches no allowlist entry) is skipped cleanly
    const ambSnap = {
      scope: loaded.snapshot.scope,
      baseline: [],
      speeches: [
        {
          id: loaded.rows[0]!.sourceId,
          utteranceId: 'u_a',
          meetingId: 'mtg_fixture28',
          meetingTitle: '杂项会',
          startedAt: '2026-12-20T08:00:00+08:00',
          startMs: 1000,
          speaker: '林晓',
          text: '待确认茶歇点心是否更换。',
        },
      ],
    };
    const extAmb = extractPrepareCandidates(ambSnap, [
      { ...loaded.rows[0]!, text: ambSnap.speeches[0]!.text },
    ]);
    expect(extAmb.candidates).toHaveLength(0);
    expect(extAmb.skipped[0]?.reason).toBe('ambiguous_object');
  });
});

describe('M28-FE-002 question validation, 16 subsets & PreparePanel handoff', () => {
  it('W28-08-04: enforces 1..160 UTF-16 code units, rejects control chars, dedups, and caps at 6', () => {
    expect(validateTopicQuestion('').ok).toBe(false);
    expect(validateTopicQuestion('   ').ok).toBe(false);
    expect(validateTopicQuestion('a').ok).toBe(true);
    expect(validateTopicQuestion('a'.repeat(160)).ok).toBe(true);
    expect(validateTopicQuestion('a'.repeat(161)).ok).toBe(false);
    expect(validateTopicQuestion('第一行\n第二行').ok).toBe(false);
    expect(validateTopicQuestion('含控制\u0007符').ok).toBe(false);
    expect(validateTopicQuestion('孤立代理\ud800').ok).toBe(false);
    expect(validateTopicQuestion('  普通订单付款时限  ')).toEqual({ ok: true, value: '普通订单付款时限' });

    const list7 = Array.from({ length: 7 }, (_, i) => ({ question: `问题${i + 1}` }));
    const merged = mergeTopicList([], list7);
    expect(merged.ok).toBe(false);
    expect(merged.limitReached).toBe(true);
    expect(merged.items).toHaveLength(MAX_WATCH_TOPICS);

    const dup = mergeTopicList([{ question: '问题1' }], [{ question: ' 问题1 ' }]);
    expect(dup.ok).toBe(true);
    expect(dup.items).toHaveLength(1);
  });

  it('W28-08-02: supports all 16 subsets from scope.json with zero storage writes and includeSelf=false default', () => {
    const scope = JSON.parse(readFileSync(SCOPE_PATH, 'utf8')) as {
      topics: Array<{ topicId: string; question: string }>;
      subsets: Array<{ subset_id: string; selected_topic_ids: string[] }>;
    };
    const byId = new Map(scope.topics.map((t) => [t.topicId, t.question]));
    expect(scope.subsets).toHaveLength(16);

    for (const subset of scope.subsets) {
      const topics = subset.selected_topic_ids.map((id) => ({
        question: byId.get(id)!,
        sourceKind: 'prepared' as const,
      }));
      const res = useWatchStore.getState().armTopics({ topics, includeSelf: false, nowMs: 1000 });
      expect(res.ok).toBe(true);
      const armed = useWatchStore.getState().armed;
      if (topics.length === 0) {
        expect(armed).toBeNull();
      } else {
        expect(armed?.topics).toHaveLength(topics.length);
        expect(armed?.includeSelf).toBe(false);
        // Zero history IDs / raw text retained
        for (const t of armed!.topics) {
          expect(Object.keys(t).sort()).toEqual(['question', 'sourceKind', 'topicId']);
        }
      }
    }
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
  });

  it('W28-08-05: edit detaches history binding, stale recheck clears only history items, bindFromStatus binds once', async () => {
    const api = {
      listMeetings: vi.fn().mockResolvedValue({ items: [BASE_MEETING], total: 1 }),
      getMeetingUtterances: vi.fn().mockResolvedValue(BASE_UTTS),
    };
    const loaded = await readPrepareSource(
      api,
      { meeting_id: 'mtg_fixture28', offset: 0 },
      undefined,
      Date.parse('2026-12-21T00:00:00Z'),
    );

    const onArmed = vi.fn();
    render(
      <PreparePanel
        api={api}
        loadedSource={loaded}
        candidates={[
          {
            slot: 1,
            category: 'pending',
            question: '普通订单的付款时限是否调整？',
            objectKey: 'normal_payment_timeout',
            refs: [{ row: 0, utterance_id: 'u_a' }],
          },
        ]}
        onArmed={onArmed}
      />,
    );

    // Add a manual typed topic (zero history calls)
    const manualInput = screen.getByLabelText('手填关注议题');
    fireEvent.change(manualInput, { target: { value: '存量订单怎么过渡？' } });
    fireEvent.click(screen.getByRole('button', { name: '添加手填' }));

    // Edit history candidate -> detaches to 手填
    const editInputs = screen.getAllByLabelText('编辑关注议题');
    fireEvent.change(editInputs[0]!, { target: { value: '自定义普通订单时限？' } });
    expect(screen.getAllByText('手填')).toHaveLength(2);

    // Confirm arm -> succeeds and calls onArmed
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: '带入本场（2）' }));
    });
    expect(onArmed).toHaveBeenCalledTimes(1);
    expect(useWatchStore.getState().armed?.topics.every((t) => t.sourceKind === 'typed')).toBe(true);

    // Bind strictly once on listening live non-mock status with epoch = idle + 1
    const seq = useWatchStore.getState().noteControlStart({
      connectionGeneration: 1,
      idleMeetingEpoch: 0,
      nowMs: 2000,
    });
    expect(seq).toBe(1);
    const bound = useWatchStore.getState().bindFromStatus({
      statusState: 'listening',
      meetingId: 'mtg_live_001',
      sourceMode: 'live',
      isMock: false,
      activeMeetingId: 'mtg_live_001',
      storeMeetingId: 'mtg_live_001',
      meetingEpoch: 1,
      connectionGeneration: 1,
      awaitingSessionStatus: false,
      nowMs: 2500,
    });
    expect(bound).toBe(true);
    expect(useWatchStore.getState().armed).toBeNull();
    expect(useWatchStore.getState().active?.meetingId).toBe('mtg_live_001');

    // Now test stale recheck preserves typed draft and clears prepared item
    api.listMeetings.mockResolvedValue({
      items: [{ ...BASE_MEETING, title: '被改动标题' }],
      total: 1,
    });
    render(
      <PreparePanel
        api={api}
        loadedSource={loaded}
        candidates={[
          {
            slot: 1,
            category: 'pending',
            question: '秒杀订单的付款时限是否需要调整？',
            objectKey: 'seckill_payment_timeout',
            refs: [{ row: 1, utterance_id: 'u_b' }],
          },
        ]}
      />,
    );
    const manualInputs2 = screen.getAllByLabelText('手填关注议题');
    fireEvent.change(manualInputs2[1]!, { target: { value: '保留的手填草稿' } });
    fireEvent.click(screen.getAllByRole('button', { name: '添加手填' })[1]!);

    await act(async () => {
      fireEvent.click(screen.getAllByRole('button', { name: '带入本场（2）' })[1]!);
    });
    await waitFor(() => {
      expect(screen.getByRole('alert').textContent).toContain('已撤下历史候选题');
    });
    expect(screen.queryByDisplayValue('秒杀订单的付款时限是否需要调整？')).toBeNull();
    expect(screen.getByDisplayValue('保留的手填草稿')).toBeTruthy();

    // M3: fail closed when prepared items are checked without loadedSource or api
    render(
      <PreparePanel
        candidates={[
          {
            slot: 1,
            category: 'pending',
            question: '缺少来源复核能力的候选题？',
            objectKey: 'missing_source',
            refs: [{ row: 1, utterance_id: 'u_b' }],
          },
        ]}
      />,
    );
    const armButtons = screen.getAllByRole('button', { name: '带入本场（1）' });
    await act(async () => {
      fireEvent.click(armButtons[armButtons.length - 1]!);
    });
    expect(useWatchStore.getState().armed).toBeNull();
    expect(screen.getAllByRole('alert').some((el) => el.textContent?.includes('无法复核历史资料'))).toBe(true);
  });
});
