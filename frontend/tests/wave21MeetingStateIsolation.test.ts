// M21-FE-003 — 连续会议状态隔离（Wave 21 工作组 B）
// 覆盖：A → idle → B 残留；A 迟到事件；B 异步加载 / 说话人更新 / 重聚类 / 追问晚于 C 返回；
// 相同会议重复加载；真实事件乱序；空闲查阅与跨会偏好保留。
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { LocalCoreApiClient } from '../src/services/apiClient';
import { useMeetingStore } from '../src/stores/meetingStore';
import type {
  MeetingQaItem,
  MeetingSegment,
  MeetingUtterance,
  WsAskDonePayload,
  WsErrorPayload,
  WsExplainDonePayload,
  WsStatusPayload,
  WsTranscriptFinalPayload,
  WsTranscriptPartialPayload,
} from '../src/types/contract';

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function emitStatus(
  meetingId: string | null,
  state: 'listening' | 'paused' | 'idle' = 'listening',
  meetingTitle?: string,
): void {
  const payload: WsStatusPayload = {
    state,
    backend_ready: true,
    ws_connected: true,
    audio_levels: { loopback: 0, mic: 0 },
    error: null,
    meeting_id: meetingId,
  };
  if (meetingId !== null && meetingTitle) {
    payload.meeting_title = meetingTitle;
  }
  useMeetingStore.getState().handleStatusEvent(payload);
}

function utterance(meetingId: string, utteranceId: string, text: string): MeetingUtterance {
  return {
    utterance_id: utteranceId,
    meeting_id: meetingId,
    speaker_id: 'spk_other',
    speaker_name: '他人',
    speaker_color: '#2563eb',
    channel: 'loopback',
    text,
    start_ms: 0,
    end_ms: 1000,
  };
}

function transcriptFinal(
  meetingId: string,
  utteranceId: string,
  text: string,
): WsTranscriptFinalPayload {
  return {
    utterance_id: utteranceId,
    meeting_id: meetingId,
    channel: 'loopback',
    speaker_id: 'spk_other',
    speaker_name: '他人',
    speaker_color: '#2563eb',
    text,
    start_ms: 0,
    end_ms: 1000,
  };
}

function segment(meetingId: string, segmentId: string): MeetingSegment {
  return {
    segment_id: segmentId,
    meeting_id: meetingId,
    seq_num: 1,
    speaker_id: 'spk_other',
    speaker_name: '他人',
    speaker_color: '#2563eb',
    start_ms: 0,
    end_ms: 1000,
    raw_text: '段',
    utterance_ids: [],
    is_merged: false,
    status: 'done',
    explanation: null,
  };
}

function hydrateApi(parts: {
  utterances?: Promise<MeetingUtterance[]>;
  segments?: Promise<MeetingSegment[]>;
  qas?: Promise<MeetingQaItem[]>;
}): LocalCoreApiClient {
  return {
    getCurrentMeeting: vi.fn(async () => ({ meeting: null })),
    getMeetingUtterances: vi.fn(() => parts.utterances ?? Promise.resolve([])),
    getMeetingSegments: vi.fn(() => parts.segments ?? Promise.resolve([])),
    getMeetingQas: vi.fn(() => parts.qas ?? Promise.resolve([])),
  } as unknown as LocalCoreApiClient;
}

async function flushMicrotasks(): Promise<void> {
  await Promise.resolve();
  await Promise.resolve();
  await Promise.resolve();
}

beforeEach(() => {
  localStorage.clear();
  useMeetingStore.getState().reset();
});

describe('M21-FE-003 连续会议状态隔离', () => {
  it('AC-1 A → idle → B：进入新会即清空 A 的转写 / partial / 分段 / 问答，B 未完成加载不显示 A', async () => {
    emitStatus('mtg_a', 'listening', '评审 A');
    useMeetingStore.getState().handleTranscriptPartial({
      meeting_id: 'mtg_a',
      channel: 'loopback',
      speaker_id: 'spk_other',
      speaker_name: '他人',
      speaker_color: '#2563eb',
      text: 'A 正在说',
      start_ms: 500,
    } as WsTranscriptPartialPayload);
    useMeetingStore.getState().handleTranscriptFinal(transcriptFinal('mtg_a', 'utt_a1', 'A 的转写'));
    useMeetingStore.getState().handleSegmentCreated({
      ...segment('mtg_a', 'seg_a1'),
      seq_num: 1,
      raw_text: 'A 的段',
      utterance_ids: ['utt_a1'],
      status: 'done',
    });
    useMeetingStore.getState().handleAskDone({
      ask_id: 'ask_a1',
      meeting_id: 'mtg_a',
      question: 'A 的问题',
      answer_md: 'A 的答案',
      citations: [],
      model: 'm',
      provider: 'p',
      is_mock: true,
    } as WsAskDonePayload);

    expect(useMeetingStore.getState().utterances).toHaveLength(1);
    expect(useMeetingStore.getState().segments).toHaveLength(1);
    expect(useMeetingStore.getState().qas).toHaveLength(1);

    // A 结束 → idle：既有空闲查阅仍可看 A 的内容
    emitStatus(null, 'idle');
    expect(useMeetingStore.getState().meetingState).toBe('idle');
    expect(useMeetingStore.getState().utterances.map((u) => u.utterance_id)).toEqual(['utt_a1']);

    // B 开始（尚未 hydrate）：不得残留任何 A 内容
    emitStatus('mtg_b', 'listening', '评审 B');
    const afterB = useMeetingStore.getState();
    expect(afterB.meetingId).toBe('mtg_b');
    expect(afterB.utterances).toEqual([]);
    expect(afterB.segments).toEqual([]);
    expect(afterB.qas).toEqual([]);
    expect(afterB.partialsByChannel).toEqual({});
    expect(afterB.renderedAttempts).toEqual({});
    expect(afterB.rightDrawerTab).toBe('ask');
    expect(afterB.rightPreview.docId).toBeNull();
    expect(afterB.askDraft.question).toBe('');
    expect(afterB.loadingHistory).toBe(true);

    const d = deferred<MeetingUtterance[]>();
    const p = useMeetingStore
      .getState()
      .hydrateCurrentMeeting(hydrateApi({ utterances: d.promise }), 'mtg_b');
    expect(useMeetingStore.getState().loadingHistory).toBe(true);
    expect(useMeetingStore.getState().utterances).toEqual([]);

    d.resolve([utterance('mtg_b', 'utt_b1', 'B 的转写')]);
    await p;
    expect(useMeetingStore.getState().utterances.map((u) => u.text)).toEqual(['B 的转写']);
    expect(useMeetingStore.getState().loadingHistory).toBe(false);
  });

  it('AC-1 A 迟到的转写 / 解释 / 问答 / 错误 / 说话人事件不改 B', () => {
    emitStatus('mtg_b', 'listening', '评审 B');
    useMeetingStore.getState().handleTranscriptFinal(transcriptFinal('mtg_b', 'utt_b1', 'B 的转写'));
    useMeetingStore.getState().handleSegmentCreated({
      ...segment('mtg_b', 'seg_b1'),
      raw_text: 'B 的段',
    });
    useMeetingStore.getState().handleAskDone({
      ask_id: 'ask_b1',
      meeting_id: 'mtg_b',
      question: 'B 的问题',
      answer_md: 'B 的答案',
      citations: [],
      model: 'm',
      provider: 'p',
      is_mock: true,
    } as WsAskDonePayload);

    const snapshot = JSON.stringify({
      meetingId: useMeetingStore.getState().meetingId,
      meetingState: useMeetingStore.getState().meetingState,
      utterances: useMeetingStore.getState().utterances,
      segments: useMeetingStore.getState().segments,
      qas: useMeetingStore.getState().qas,
      partialsByChannel: useMeetingStore.getState().partialsByChannel,
      renderedAttempts: useMeetingStore.getState().renderedAttempts,
      lastError: useMeetingStore.getState().lastError,
      rightDrawerTab: useMeetingStore.getState().rightDrawerTab,
      rightPreview: useMeetingStore.getState().rightPreview,
      askDraft: useMeetingStore.getState().askDraft,
      recluster: useMeetingStore.getState().recluster,
    });

    const store = useMeetingStore.getState();
    store.handleTranscriptPartial({
      meeting_id: 'mtg_a',
      channel: 'loopback',
      speaker_id: 'spk_other',
      speaker_name: '他人',
      speaker_color: '#2563eb',
      text: 'A 迟到 partial',
      start_ms: 1,
    } as WsTranscriptPartialPayload);
    store.handleTranscriptFinal(transcriptFinal('mtg_a', 'utt_a_late', 'A 迟到转写'));
    store.handleExplainDelta({
      segment_id: 'seg_a_late',
      meeting_id: 'mtg_a',
      section: 'talk',
      delta: 'A 迟到解释',
    });
    store.handleExplainDone({
      segment_id: 'seg_a_late',
      meeting_id: 'mtg_a',
      verbosity: 'standard',
      sections: { talk: '', logic: '', relation: '', questions: '' },
      content_md: '',
      citations: [],
      model: '',
      provider: '',
      is_mock: false,
      used_fallback: false,
      latency_ms: 0,
    } as WsExplainDonePayload);
    store.handleAskDelta({ ask_id: 'ask_a_late', meeting_id: 'mtg_a', delta: 'A 迟到回答' });
    store.handleAskDone({
      ask_id: 'ask_a_late',
      meeting_id: 'mtg_a',
      question: 'q',
      answer_md: 'a',
      citations: [],
      model: '',
      provider: '',
      is_mock: false,
    } as WsAskDonePayload);
    store.handleUtteranceSpeakerUpdated({
      utterance_id: 'utt_b1',
      meeting_id: 'mtg_a',
      channel: 'loopback',
      speaker_id: 'spk_other',
      speaker_name: 'A 的说话人',
      speaker_color: '#000000',
      speaker_confidence: 0.1,
      text: 'A 迟到改说话人',
      start_ms: 0,
      end_ms: 1,
    });
    store.handleSpeakerUpdated({
      speaker_id: 'spk_other',
      id: 'spk_other',
      name: 'A 的全局名字',
      speaker_name: 'A 的全局名字',
      color: '#000000',
      meeting_id: 'mtg_a',
    });
    store.handleWsError({
      code: 'EXPLAIN_FAILED',
      message: 'A 迟到错误',
      segment_id: 'seg_a_late',
      meeting_id: 'mtg_a',
    } as WsErrorPayload & { meeting_id: string });

    expect(
      JSON.stringify({
        meetingId: useMeetingStore.getState().meetingId,
        meetingState: useMeetingStore.getState().meetingState,
        utterances: useMeetingStore.getState().utterances,
        segments: useMeetingStore.getState().segments,
        qas: useMeetingStore.getState().qas,
        partialsByChannel: useMeetingStore.getState().partialsByChannel,
        renderedAttempts: useMeetingStore.getState().renderedAttempts,
        lastError: useMeetingStore.getState().lastError,
        rightDrawerTab: useMeetingStore.getState().rightDrawerTab,
        rightPreview: useMeetingStore.getState().rightPreview,
        askDraft: useMeetingStore.getState().askDraft,
        recluster: useMeetingStore.getState().recluster,
      }),
    ).toBe(snapshot);
  });

  it('AC-2 B 的异步加载晚于 C 返回：C 的 ID、文本及加载状态均正确', async () => {
    emitStatus('mtg_b', 'listening', '评审 B');
    const dB = deferred<MeetingUtterance[]>();
    const pB = useMeetingStore
      .getState()
      .hydrateCurrentMeeting(hydrateApi({ utterances: dB.promise }), 'mtg_b');
    await flushMicrotasks();

    emitStatus('mtg_c', 'listening', '评审 C');
    expect(useMeetingStore.getState().meetingId).toBe('mtg_c');
    const dC = deferred<MeetingUtterance[]>();
    const pC = useMeetingStore
      .getState()
      .hydrateCurrentMeeting(hydrateApi({ utterances: dC.promise }), 'mtg_c');
    dC.resolve([utterance('mtg_c', 'utt_c1', 'C 的转写')]);
    await pC;
    expect(useMeetingStore.getState().utterances.map((u) => u.text)).toEqual(['C 的转写']);
    expect(useMeetingStore.getState().loadingHistory).toBe(false);

    dB.resolve([utterance('mtg_b', 'utt_b1', 'B 的旧加载')]);
    await pB;
    expect(useMeetingStore.getState().meetingId).toBe('mtg_c');
    expect(useMeetingStore.getState().utterances.map((u) => u.text)).toEqual(['C 的转写']);
    expect(useMeetingStore.getState().loadingHistory).toBe(false);
  });

  it('AC-2 说话人更新响应晚于 C 返回：不改 C 的转写与说话人', async () => {
    emitStatus('mtg_b', 'listening', '评审 B');
    useMeetingStore.getState().handleTranscriptFinal(transcriptFinal('mtg_b', 'utt_shared', 'B 的转写'));

    const d = deferred<MeetingUtterance>();
    const api = {
      updateUtteranceSpeaker: vi.fn(() => d.promise),
    } as unknown as LocalCoreApiClient;
    const p = useMeetingStore
      .getState()
      .reassignUtteranceSpeaker(api, 'utt_shared', { newSpeakerName: 'B 新说话人' });
    await flushMicrotasks();

    emitStatus('mtg_c', 'listening', '评审 C');
    useMeetingStore.getState().handleTranscriptFinal(transcriptFinal('mtg_c', 'utt_shared', 'C 的转写'));

    d.resolve({
      ...utterance('mtg_b', 'utt_shared', 'B 的转写'),
      speaker_id: 'spk_new',
      speaker_name: 'B 新说话人',
      speaker_color: '#111111',
      speaker_confidence: 1,
    });
    await p;

    const state = useMeetingStore.getState();
    expect(state.meetingId).toBe('mtg_c');
    expect(state.utterances).toHaveLength(1);
    expect(state.utterances[0].text).toBe('C 的转写');
    expect(state.utterances[0].speaker_name).toBe('他人');
  });

  it('AC-2 重聚类响应晚于 C 返回：C 的重聚类状态不被 B 的建议覆盖', async () => {
    emitStatus('mtg_b', 'listening', '评审 B');
    const d = deferred<{ suggestions: unknown[]; cluster_count: number; utterance_count: number }>();
    const api = {
      suggestSpeakerRecluster: vi.fn(() => d.promise),
    } as unknown as LocalCoreApiClient;
    const p = useMeetingStore.getState().requestReclusterSuggestions(api, 'mtg_b');
    await flushMicrotasks();

    emitStatus('mtg_c', 'listening', '评审 C');
    expect(useMeetingStore.getState().recluster.status).toBe('idle');

    d.resolve({
      suggestions: [
        {
          utterance_id: 'utt_b1',
          current_speaker_id: 'spk_other',
          current_speaker_name: '他人',
          suggested_speaker_id: 'spk_x',
          suggested_speaker_name: 'B 建议',
          confidence: 0.9,
          reason: '',
        },
      ],
      cluster_count: 1,
      utterance_count: 1,
    });
    await p;

    expect(useMeetingStore.getState().meetingId).toBe('mtg_c');
    expect(useMeetingStore.getState().recluster.status).toBe('idle');
    expect(useMeetingStore.getState().recluster.suggestions).toEqual([]);
  });

  it('AC-2 追问响应晚于 C 返回：不写 C 的 qas，也不改 C 的加载状态', async () => {
    emitStatus('mtg_b', 'listening', '评审 B');
    useMeetingStore.getState().setAskDraftQuestion('B 的追问');
    const d = deferred<Record<string, unknown>>();
    const api = {
      askMeetingQuestion: vi.fn(() => d.promise),
    } as unknown as LocalCoreApiClient;
    const p = useMeetingStore.getState().askQuestion(api);
    await flushMicrotasks();
    expect(useMeetingStore.getState().askingQuestion).toBe(true);

    emitStatus('mtg_c', 'listening', '评审 C');
    expect(useMeetingStore.getState().askingQuestion).toBe(false);

    d.resolve({
      ask_id: 'ask_b_late',
      meeting_id: 'mtg_b',
      question: 'B 的追问',
      answer_md: 'B 的回答',
      citations: [],
      is_mock: false,
      status: 'done',
    });
    await p;

    const state = useMeetingStore.getState();
    expect(state.meetingId).toBe('mtg_c');
    expect(state.qas).toEqual([]);
    expect(state.askingQuestion).toBe(false);
    expect(state.askDraft.question).toBe('');
  });

  it('相同会议重复加载：只有最新一代结果落盘，旧一代晚到被丢弃', async () => {
    emitStatus('mtg_b', 'listening', '评审 B');
    const d1 = deferred<MeetingUtterance[]>();
    const d2 = deferred<MeetingUtterance[]>();
    const p1 = useMeetingStore
      .getState()
      .hydrateCurrentMeeting(hydrateApi({ utterances: d1.promise }), 'mtg_b');
    await flushMicrotasks();
    const p2 = useMeetingStore
      .getState()
      .hydrateCurrentMeeting(hydrateApi({ utterances: d2.promise }), 'mtg_b');
    await flushMicrotasks();

    d2.resolve([utterance('mtg_b', 'utt_new', '最新一次加载')]);
    await p2;
    d1.resolve([utterance('mtg_b', 'utt_old', '旧一次加载')]);
    await p1;

    expect(useMeetingStore.getState().utterances.map((u) => u.text)).toEqual(['最新一次加载']);
    expect(useMeetingStore.getState().loadingHistory).toBe(false);
    expect(useMeetingStore.getState().meetingId).toBe('mtg_b');
  });

  it('真实事件乱序：B 的 explain.done 先于 segment.created 到达仍生效；夹带的 A 迟到事件被忽略', () => {
    emitStatus('mtg_b', 'listening', '评审 B');
    useMeetingStore.getState().handleExplainDone({
      segment_id: 'seg_b1',
      meeting_id: 'mtg_b',
      verbosity: 'standard',
      sections: { talk: '先到的终稿', logic: '', relation: '', questions: '' },
      content_md: '先到的终稿',
      citations: [],
      model: 'm',
      provider: 'p',
      is_mock: true,
      used_fallback: false,
      latency_ms: 1,
    } as WsExplainDonePayload);
    expect(useMeetingStore.getState().segments[0].explanation?.sections.talk).toBe('先到的终稿');

    useMeetingStore.getState().handleSegmentCreated({
      ...segment('mtg_b', 'seg_b1'),
      raw_text: '后到的段',
    });
    const segB = useMeetingStore.getState().segments.find((s) => s.segment_id === 'seg_b1');
    expect(segB?.raw_text).toBe('后到的段');
    expect(segB?.explanation?.sections.talk).toBe('先到的终稿');

    useMeetingStore.getState().handleExplainDelta({
      segment_id: 'seg_b1',
      meeting_id: 'mtg_a',
      section: 'talk',
      delta: 'A 的迟到增量',
    });
    expect(useMeetingStore.getState().segments[0].explanation?.sections.talk).toBe('先到的终稿');
  });

  it('AC-3 保留：空闲查阅、跨会偏好与后台纪要通知不受清场影响', async () => {
    emitStatus('mtg_a', 'listening', '评审 A');
    useMeetingStore.getState().handleTranscriptFinal(transcriptFinal('mtg_a', 'utt_a1', 'A 的转写'));
    useMeetingStore.setState({
      selectedKbIds: ['kb_a'],
      kbScopeInitialized: true,
      bookmarkedSegmentIds: { seg_a1: true },
      backgroundSummary: {
        status: 'generating',
        meetingId: 'mtg_a',
        meetingTitle: '评审 A',
        error: null,
      },
    });

    emitStatus(null, 'idle');
    expect(useMeetingStore.getState().utterances).toHaveLength(1);

    emitStatus('mtg_b', 'listening', '评审 B');
    expect(useMeetingStore.getState().selectedKbIds).toEqual(['kb_a']);
    expect(useMeetingStore.getState().bookmarkedSegmentIds).toEqual({ seg_a1: true });
    expect(useMeetingStore.getState().backgroundSummary.meetingId).toBe('mtg_a');
    expect(useMeetingStore.getState().backgroundSummary.status).toBe('generating');

    emitStatus(null, 'idle');
    // 无活动会议时的“空闲查阅” hydrate（无 target）仍能载入最近记录
    const api = hydrateApi({
      utterances: Promise.resolve([utterance('mtg_latest', 'utt_latest', '最近记录')]),
    });
    (api.getCurrentMeeting as unknown as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      meeting: { id: 'mtg_latest', title: '最近记录', status: 'ended', source_mode: 'mock' },
    });
    await useMeetingStore.getState().hydrateCurrentMeeting(api);
    expect(useMeetingStore.getState().meetingId).toBe('mtg_latest');
    expect(useMeetingStore.getState().utterances.map((u) => u.text)).toEqual(['最近记录']);
  });

  it('同一会议重复 status 不清空其内容（只对真正的上下文切换清场）', () => {
    emitStatus('mtg_b', 'listening', '评审 B');
    useMeetingStore.getState().handleTranscriptFinal(transcriptFinal('mtg_b', 'utt_b1', 'B 的转写'));
    emitStatus('mtg_b', 'listening', '评审 B');
    expect(useMeetingStore.getState().utterances).toHaveLength(1);
    expect(useMeetingStore.getState().meetingId).toBe('mtg_b');
  });
});
