import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MeetingPage } from '../src/pages/MeetingPage';
import {
  ApiClientError,
  LocalCoreApiClient,
  type FetchImpl,
} from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { useKbStore } from '../src/stores/kbStore';
import { useMeetingStore } from '../src/stores/meetingStore';
import { useSettingsStore } from '../src/stores/settingsStore';
import type {
  MeetingSegment,
  MeetingUtterance,
  ReclusterApplyResponse,
  ReclusterSuggestResponse,
} from '../src/types/contract';

const MEETING_ID = 'mtg_w18';

function utterance(id: string, speakerId: string, speakerName: string): MeetingUtterance {
  return {
    utterance_id: id,
    meeting_id: MEETING_ID,
    speaker_id: speakerId,
    speaker_name: speakerName,
    speaker_color: '#14B8A6',
    channel: 'loopback',
    text: `原文 ${id}`,
    start_ms: 1000,
    end_ms: 2000,
  };
}

function segment(speakerId: string, speakerName: string): MeetingSegment {
  return {
    segment_id: 'seg_1',
    meeting_id: MEETING_ID,
    seq_num: 1,
    speaker_id: speakerId,
    speaker_name: speakerName,
    speaker_color: '#14B8A6',
    start_ms: 1000,
    end_ms: 2000,
    raw_text: '原文 utt_1',
    utterance_ids: ['utt_1'],
    is_merged: false,
    status: 'done',
    explanation: null,
  };
}

function suggestResponse(): ReclusterSuggestResponse {
  return {
    meeting_id: MEETING_ID,
    cluster_count: 2,
    utterance_count: 3,
    match_threshold: 0.54,
    suggestions: [
      {
        utterance_id: 'utt_1',
        current_speaker_id: 'spk_a',
        current_speaker_name: '他人 1',
        suggested_speaker_id: 'spk_b',
        suggested_speaker_name: '产品-周云',
        is_new_speaker: false,
        confidence: 0.87,
        text_snippet: '这句其实是周云在说',
      },
      {
        utterance_id: 'utt_2',
        current_speaker_id: 'spk_a',
        current_speaker_name: '他人 1',
        suggested_speaker_id: 'new_1',
        suggested_speaker_name: '新说话人 1',
        is_new_speaker: true,
        confidence: 0.642,
        text_snippet: '这句来自一位新参会人',
      },
      {
        // Unchanged row: must never appear in the diff or in the apply payload
        utterance_id: 'utt_3',
        current_speaker_id: 'spk_b',
        current_speaker_name: '产品-周云',
        suggested_speaker_id: 'spk_b',
        suggested_speaker_name: '产品-周云',
        is_new_speaker: false,
        confidence: 0.91,
        text_snippet: '这句归属没有变化',
      },
    ],
  };
}

function applyResponse(): ReclusterApplyResponse {
  return {
    meeting_id: MEETING_ID,
    applied: true,
    updated_count: 2,
    created_speakers: [
      {
        id: 'spk_new',
        name: '他人 3',
        role: 'other',
        color: '#8B5CF6',
        meeting_id: MEETING_ID,
      },
    ],
    removed_speaker_ids: [],
    speakers: [],
  };
}

interface Mocks {
  apiClient: Record<string, ReturnType<typeof vi.fn>>;
  suggest: ReturnType<typeof vi.fn>;
  apply: ReturnType<typeof vi.fn>;
  listSpeakers: ReturnType<typeof vi.fn>;
  getMeetingUtterances: ReturnType<typeof vi.fn>;
  getMeetingSegments: ReturnType<typeof vi.fn>;
  getMeetingQas: ReturnType<typeof vi.fn>;
}

function setup(overrides: {
  meetingState?: 'idle' | 'listening' | 'paused';
  suggest?: ReturnType<typeof vi.fn>;
  apply?: ReturnType<typeof vi.fn>;
} = {}): Mocks {
  const suggest = overrides.suggest ?? vi.fn(async () => suggestResponse());
  const apply = overrides.apply ?? vi.fn(async () => applyResponse());
  const listSpeakers = vi.fn(async () => [
    { id: 'spk_a', name: '他人 1', role: 'other', color: '#14B8A6' },
    { id: 'spk_b', name: '产品-周云', role: 'other', color: '#E5484D' },
  ]);
  const getMeetingUtterances = vi.fn(async () => [
    utterance('utt_1', 'spk_b', '产品-周云'),
    utterance('utt_2', 'spk_new', '他人 3'),
    utterance('utt_3', 'spk_b', '产品-周云'),
  ]);
  const getMeetingSegments = vi.fn(async () => [segment('spk_b', '产品-周云')]);
  const getMeetingQas = vi.fn(async () => []);

  const apiClient = {
    getCurrentMeeting: vi.fn(async () => ({ meeting: null })),
    listKnowledgeBases: vi.fn(async () => ({ items: [], active_embedding: null })),
    getAudioDevices: vi.fn(async () => ({
      outputs: [],
      inputs: [],
      backend: 'mock',
      is_mock: true,
    })),
    getActiveTerms: vi.fn(async () => ({ items: [], hotwords: [] })),
    listSpeakers,
    suggestSpeakerRecluster: suggest,
    applySpeakerRecluster: apply,
    getMeetingUtterances,
    getMeetingSegments,
    getMeetingQas,
  };

  useConnectionStore.setState({
    apiClient: apiClient as unknown as LocalCoreApiClient,
    wsState: 'connected',
    serverStatus: {
      state: overrides.meetingState ?? 'paused',
      backend_ready: true,
      ws_connected: true,
      audio_levels: { loopback: 0, mic: 0 },
      error: null,
    } as never,
  });
  useMeetingStore.setState({
    meetingId: MEETING_ID,
    hydratedMeetingId: MEETING_ID,
    meetingState: overrides.meetingState ?? 'paused',
    utterances: [
      utterance('utt_1', 'spk_a', '他人 1'),
      utterance('utt_2', 'spk_a', '他人 1'),
      utterance('utt_3', 'spk_b', '产品-周云'),
    ],
    segments: [segment('spk_a', '他人 1')],
  });

  return {
    apiClient,
    suggest,
    apply,
    listSpeakers,
    getMeetingUtterances,
    getMeetingSegments,
    getMeetingQas,
  };
}

describe('Wave 18 speaker recluster suggestion diff (M18-FE-002)', () => {
  beforeEach(() => {
    localStorage.clear();
    useSettingsStore.getState().reset();
    useKbStore.getState().reset();
    useMeetingStore.getState().reset();
    useConnectionStore.setState({
      bridgeAvailable: true,
      wsState: 'connected',
      serverStatus: null,
      apiClient: null,
      lastWsError: null,
    });
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('renders only changed suggestions with original → suggested speaker, confidence, snippet and new-speaker marker', async () => {
    const mocks = setup();
    render(<MeetingPage />);

    fireEvent.click(screen.getByTestId('speaker-status'));
    fireEvent.click(screen.getByTestId('recluster-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('recluster-suggestion-utt_1')).toBeInTheDocument();
    });
    expect(mocks.suggest).toHaveBeenCalledWith(MEETING_ID);

    const first = screen.getByTestId('recluster-suggestion-utt_1');
    expect(first.querySelector('[data-testid="recluster-current-speaker"]')).toHaveTextContent(
      '他人 1',
    );
    expect(first.querySelector('[data-testid="recluster-suggested-speaker"]')).toHaveTextContent(
      '产品-周云',
    );
    expect(first.querySelector('[data-testid="recluster-confidence"]')).toHaveTextContent(
      '置信度 87%',
    );
    expect(first.querySelector('[data-testid="recluster-snippet"]')).toHaveTextContent(
      '这句其实是周云在说',
    );
    expect(screen.queryByTestId('recluster-new-speaker-utt_1')).toBeNull();

    const second = screen.getByTestId('recluster-suggestion-utt_2');
    expect(second.querySelector('[data-testid="recluster-suggested-speaker"]')).toHaveTextContent(
      '新说话人 1',
    );
    expect(screen.getByTestId('recluster-new-speaker-utt_2')).toHaveTextContent('新说话人');
    expect(second.querySelector('[data-testid="recluster-confidence"]')).toHaveTextContent(
      '置信度 64%',
    );

    // Unchanged rows stay out of the diff
    expect(screen.queryByTestId('recluster-suggestion-utt_3')).toBeNull();
    expect(screen.getByTestId('recluster-count-badge')).toHaveTextContent('2 条建议');

    // Nothing is applied before the user confirms
    expect(mocks.apply).not.toHaveBeenCalled();
  });

  it('shows 无需调整 when the backend returns no changed suggestions', async () => {
    setup({
      suggest: vi.fn(async () => ({
        meeting_id: MEETING_ID,
        cluster_count: 1,
        utterance_count: 2,
        suggestions: [
          {
            utterance_id: 'utt_1',
            current_speaker_id: 'spk_a',
            current_speaker_name: '他人 1',
            suggested_speaker_id: 'spk_a',
            suggested_speaker_name: '他人 1',
            is_new_speaker: false,
            confidence: 0.93,
            text_snippet: '归属未变',
          },
        ],
      })),
    });
    render(<MeetingPage />);

    fireEvent.click(screen.getByTestId('speaker-status'));
    fireEvent.click(screen.getByTestId('recluster-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('recluster-empty')).toHaveTextContent('无需调整');
    });
    expect(screen.queryByTestId('recluster-accept-btn')).toBeNull();
    expect(screen.queryByTestId('recluster-suggestion-list')).toBeNull();
  });

  it('accept applies the changed assignments and refreshes transcript, explanations and speakers', async () => {
    const mocks = setup();
    render(<MeetingPage />);

    fireEvent.click(screen.getByTestId('speaker-status'));
    fireEvent.click(screen.getByTestId('recluster-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('recluster-accept-btn')).toBeInTheDocument();
    });
    const speakersCallsBefore = mocks.listSpeakers.mock.calls.length;

    fireEvent.click(screen.getByTestId('recluster-accept-btn'));

    await waitFor(() => {
      expect(mocks.apply).toHaveBeenCalledTimes(1);
    });
    expect(mocks.apply).toHaveBeenCalledWith(MEETING_ID, [
      { utterance_id: 'utt_1', speaker_id: 'spk_b' },
      { utterance_id: 'utt_2', speaker_id: 'new_1' },
    ]);

    await waitFor(() => {
      expect(screen.getByTestId('recluster-applied')).toHaveTextContent('已应用 2 条');
    });
    expect(mocks.getMeetingUtterances).toHaveBeenCalledWith(MEETING_ID);
    expect(mocks.getMeetingSegments).toHaveBeenCalledWith(MEETING_ID);
    expect(mocks.getMeetingQas).toHaveBeenCalledWith(MEETING_ID);
    expect(mocks.listSpeakers.mock.calls.length).toBeGreaterThan(speakersCallsBefore);

    // UI data matches the backend after the refresh
    const state = useMeetingStore.getState();
    expect(state.utterances.find((u) => u.utterance_id === 'utt_1')?.speaker_id).toBe('spk_b');
    expect(state.utterances.find((u) => u.utterance_id === 'utt_2')?.speaker_name).toBe('他人 3');
    expect(state.segments[0].speaker_id).toBe('spk_b');
    expect(state.recluster.suggestions).toEqual([]);
  });

  it('discard closes the suggestion diff without any request or data change', async () => {
    const mocks = setup();
    render(<MeetingPage />);

    fireEvent.click(screen.getByTestId('speaker-status'));
    fireEvent.click(screen.getByTestId('recluster-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('recluster-discard-btn')).toBeInTheDocument();
    });
    const utterancesBefore = useMeetingStore.getState().utterances;

    fireEvent.click(screen.getByTestId('recluster-discard-btn'));

    expect(screen.queryByTestId('recluster-suggestion-list')).toBeNull();
    expect(screen.queryByTestId('recluster-accept-btn')).toBeNull();
    expect(mocks.apply).not.toHaveBeenCalled();
    expect(mocks.getMeetingUtterances).not.toHaveBeenCalled();
    expect(mocks.getMeetingSegments).not.toHaveBeenCalled();
    expect(useMeetingStore.getState().utterances).toBe(utterancesBefore);
    expect(useMeetingStore.getState().recluster.suggestions).toEqual([]);
  });

  it('disables the entry while the meeting is listening and explains why', () => {
    const mocks = setup({ meetingState: 'listening' });
    render(<MeetingPage />);
    fireEvent.click(screen.getByTestId('speaker-status'));

    const button = screen.getByTestId('recluster-btn');
    expect(button).toBeDisabled();
    expect(screen.getByTestId('recluster-disabled-reason')).toHaveTextContent(
      '会议进行中不可重新聚类，请先结束会议',
    );

    fireEvent.click(button);
    expect(mocks.suggest).not.toHaveBeenCalled();
  });

  it('keeps the entry available for an ended meeting', async () => {
    const mocks = setup({ meetingState: 'idle' });
    render(<MeetingPage />);

    const button = screen.getByTestId('recluster-btn');
    expect(button).toBeEnabled();
    expect(screen.queryByTestId('recluster-disabled-reason')).toBeNull();

    fireEvent.click(button);
    await waitFor(() => {
      expect(mocks.suggest).toHaveBeenCalledTimes(1);
    });
  });

  it.each([
    [409, 'MEETING_ALREADY_ACTIVE', '会议进行中，暂不可重新聚类，请先结束会议'],
    [404, 'MEETING_NOT_FOUND', '未找到该会议，可能已被删除'],
    [422, 'VALIDATION_ERROR', '重聚类请求校验未通过：backend message'],
  ])('shows a readable error for HTTP %i', async (status, code, expected) => {
    setup({
      suggest: vi.fn(async () => {
        throw new ApiClientError('backend message', status, code);
      }),
    });
    render(<MeetingPage />);

    fireEvent.click(screen.getByTestId('speaker-status'));
    fireEvent.click(screen.getByTestId('recluster-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('recluster-error')).toHaveTextContent(expected);
    });
    expect(screen.queryByTestId('recluster-accept-btn')).toBeNull();
  });

  it('keeps the diff and shows a readable error when apply fails with 409', async () => {
    const mocks = setup({
      apply: vi.fn(async () => {
        throw new ApiClientError('meeting is active', 409, 'MEETING_ALREADY_ACTIVE');
      }),
    });
    render(<MeetingPage />);

    fireEvent.click(screen.getByTestId('speaker-status'));
    fireEvent.click(screen.getByTestId('recluster-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('recluster-accept-btn')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByTestId('recluster-accept-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('recluster-error')).toHaveTextContent(
        '会议进行中，暂不可重新聚类，请先结束会议',
      );
    });
    // Diff stays on screen so the user can retry or discard
    expect(screen.getByTestId('recluster-suggestion-utt_1')).toBeInTheDocument();
    expect(mocks.getMeetingUtterances).not.toHaveBeenCalled();
  });

  it('collapses long suggestion lists and can expand them', async () => {
    const many = Array.from({ length: 8 }, (_, index) => ({
      utterance_id: `utt_${index + 1}`,
      current_speaker_id: 'spk_a',
      current_speaker_name: '他人 1',
      suggested_speaker_id: 'spk_b',
      suggested_speaker_name: '产品-周云',
      is_new_speaker: false,
      confidence: 0.8,
      text_snippet: `第 ${index + 1} 句`,
    }));
    setup({
      suggest: vi.fn(async () => ({
        meeting_id: MEETING_ID,
        cluster_count: 2,
        utterance_count: 8,
        suggestions: many,
      })),
    });
    render(<MeetingPage />);

    fireEvent.click(screen.getByTestId('speaker-status'));
    fireEvent.click(screen.getByTestId('recluster-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('recluster-suggestion-utt_1')).toBeInTheDocument();
    });
    expect(screen.queryByTestId('recluster-suggestion-utt_8')).toBeNull();

    fireEvent.click(screen.getByTestId('recluster-toggle-expand-btn'));
    expect(screen.getByTestId('recluster-suggestion-utt_8')).toBeInTheDocument();
  });
});

describe('Wave 18 recluster api client contract (M18-FE-002)', () => {
  it('calls the suggestion and apply endpoints with the auth token', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/speakers/recluster')) {
        return new Response(JSON.stringify(suggestResponse()), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.endsWith('/speakers/recluster/apply')) {
        return new Response(JSON.stringify(applyResponse()), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response('not found', { status: 404 });
    });
    const client = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:41234',
      token: 'tok-w18',
      fetchFn: fetchMock as unknown as FetchImpl,
    });

    const suggestion = await client.suggestSpeakerRecluster('mtg/1');
    expect(suggestion.suggestions).toHaveLength(3);
    const [suggestUrl, suggestInit] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(suggestUrl).toBe(
      'http://127.0.0.1:41234/api/v1/meetings/mtg%2F1/speakers/recluster',
    );
    expect(suggestInit.method).toBe('POST');
    expect((suggestInit.headers as Record<string, string>)['X-MC-Token']).toBe('tok-w18');

    const applied = await client.applySpeakerRecluster('mtg/1', [
      { utterance_id: 'utt_1', speaker_id: 'new_1' },
    ]);
    expect(applied.updated_count).toBe(2);
    const [applyUrl, applyInit] = fetchMock.mock.calls[1] as unknown as [string, RequestInit];
    expect(applyUrl).toBe(
      'http://127.0.0.1:41234/api/v1/meetings/mtg%2F1/speakers/recluster/apply',
    );
    expect(applyInit.method).toBe('POST');
    expect(JSON.parse(String(applyInit.body))).toEqual({
      assignments: [{ utterance_id: 'utt_1', speaker_id: 'new_1' }],
    });
  });
});
