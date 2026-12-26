// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { HelpCenterModal } from '../src/components/help/HelpCenterModal';
import { FloatingOverlayView } from '../src/components/meeting/FloatingOverlayView';
import { PrivacyConsentModal, resolveEmbeddingTarget, resolveLlmTarget } from '../src/components/meeting/PrivacyConsentModal';
import { RightContextPanel } from '../src/components/meeting/RightContextPanel';
import { HistoryPage } from '../src/pages/HistoryPage';
import { MeetingPage } from '../src/pages/MeetingPage';
import { SettingsPage } from '../src/pages/SettingsPage';
import { LocalCoreApiClient } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { mergeReconnectQas, mergeReconnectSegments, useMeetingStore } from '../src/stores/meetingStore';
import { buildExplanationMarkdown } from '../src/stores/meetingStoreHelpers';
import { useSettingsStore } from '../src/stores/settingsStore';
import {
  DEFAULT_APP_SETTINGS,
  type AskMeetingQuestionResponse,
  type CitationItem,
  type MeetingQaItem,
  type MeetingSegment,
} from '../src/types/contract';

const state = useMeetingStore.getState;
const meeting_id = 'm';
const ask_id = 'a';
const question = '旧规则是什么？';
const citation_policy = 'checked_v1';
const base = { meeting_id, ask_id };
const accepted: AskMeetingQuestionResponse = { ...base, question, status: 'streaming', is_mock: true };
function citation(index: number): CitationItem {
  return {
    citation_index: index, chunk_id: 'chunk' + index, doc_id: 'doc', kb_id: 'kb',
    doc_name: '规则', version: 'V1', heading_path: '退款', snippet: '原句', score: 1,
  };
}
const done = {
  ...base, question, answer_md: '七天 [#2]', citations: [citation(2), citation(1)],
  is_mock: false, model: 'unit', provider: 'unit', citation_policy,
};
function segment(id = 'A', seq = 1): MeetingSegment {
  return {
    meeting_id, segment_id: id, seq_num: seq, start_ms: 0, end_ms: 100,
    speaker_id: 'speaker', speaker_name: '甲', speaker_color: '#333',
    raw_text: '原文' + id, utterance_ids: ['u'], is_merged: false, status: 'done',
    explanation: {
      segment_id: id, verbosity: 'standard', content_md: '旧稿', latency_ms: 1, is_mock: true,
      provider: 'mock', used_fallback: false, model: 'unit', feedback: 1,
      sections: { talk: '提议', logic: '逻辑', relation: '七天 [#2]', questions: '1. ' + question },
      citations: done.citations,
    },
  };
}
function client(partial: Partial<LocalCoreApiClient>): LocalCoreApiClient {
  return partial as LocalCoreApiClient;
}
function defer<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => { resolve = res; });
  return { resolve, promise };
}
function panel() {
  render(<RightContextPanel activeTab="ask" qas={state().qas} preview={state().rightPreview}
    onChangeTab={vi.fn()} onClickCitation={vi.fn()} />);
}
const ask = vi.fn(async () => accepted);
beforeEach(() => {
  vi.clearAllMocks();
  state().reset();
  useSettingsStore.getState().reset();
  useMeetingStore.setState({
    meetingId: meeting_id, activeMeetingId: meeting_id, hydratedMeetingId: meeting_id,
    meetingState: 'listening', segments: [segment()],
  });
  useConnectionStore.setState({
    wsState: 'connected', apiClient: client({ askMeetingQuestion: ask }), eventLog: [],
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  useConnectionStore.getState().teardown();
});

describe('Wave 23 数据去向与兼容', () => {
  const fallback = {
    id: 'fallback', name: '备用', model: 'unit', provider: 'openai_compatible',
    base_url: 'https://fallback.example/v1', has_api_key: true,
  };
  const settings = {
    ...DEFAULT_APP_SETTINGS,
    llm: {
      ...DEFAULT_APP_SETTINGS.llm, primary_profile_id: 'primary', fallback_profile_id: 'fallback',
      profiles: [{ ...fallback, id: 'primary', name: '主模型', base_url: 'http://127.0.0.1:9000' }, fallback],
    },
    embedding: {
      ...DEFAULT_APP_SETTINGS.embedding, provider: 'qwen',
      base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    },
  };

  it('W23P01 基础确认、帮助与诊断共用主备及向量模型说明', async () => {
    useSettingsStore.setState({ settings });
    const verify = (prefix: string) => {
      expect(screen.getByTestId(prefix + '-target-llm')).toHaveTextContent('本机服务');
      expect(screen.getByTestId(prefix + '-target-fallback')).toHaveTextContent('fallback.example');
      expect(screen.getByTestId(prefix + '-target-fallback')).toHaveTextContent('超时、空答或输出不完整');
      expect(screen.getByTestId(prefix + '-send-scope-retrieval-query')).toHaveTextContent('划词选中内容和会议标题');
      expect(screen.getByTestId(prefix + '-send-scope-retrieval-query-target')).toHaveTextContent('云端');
      expect(screen.getByTestId(prefix + '-send-scope-questions')).toHaveTextContent('追问不自动切换备用模型');
    };
    const one = render(<PrivacyConsentModal open onConfirm={vi.fn()} onCancel={vi.fn()} />);
    verify('privacy');
    one.unmount();
    const two = render(<HelpCenterModal open onOpenChange={vi.fn()} onReplayTour={vi.fn()} appVersion="unit" />);
    fireEvent.click(screen.getByTestId('help-tab-privacy'));
    verify('help');
    two.unmount();
    render(<SettingsPage />);
    fireEvent.click(screen.getByTestId('settings-nav-diagnostics'));
    await screen.findByTestId('settings-data-send-scope');
    verify('settings');
  });

  it('W23P02 未知地址和伪回环域名不标为本机，隐藏凭据与查询串', () => {
    for (const base_url of ['https://user:SENTINEL@127.test.example/a?api=SENTINEL', 'http://0.0.0.0', 'bad url']) {
      const config = {
        ...settings,
        llm: { ...settings.llm, profiles: [{ ...fallback, id: 'primary', provider: 'ollama', base_url }] },
        embedding: { ...settings.embedding, provider: 'ollama', base_url },
      };
      for (const target of [resolveLlmTarget(config), resolveEmbeddingTarget(config)]) {
        expect(target.kind).toBe('custom');
        expect(target.label).not.toContain('SENTINEL');
        expect(target.label).not.toMatch(/本地|本机/);
      }
    }
  });

  it('W23P03 双向事件日志只保留元数据，不保留正文、密钥、控制标题或上游报错', async () => {
    let ws!: FakeSocket;
    class FakeSocket {
      readyState = 1;
      onopen?: () => void;
      onmessage?: (event: { data: string }) => void;
      constructor() { ws = this; }
      send() {}
      close() {}
    }
    vi.stubGlobal('WebSocket', FakeSocket);
    const conn = useConnectionStore.getState();
    await conn.initialize({
      onBackendStatusChange: () => () => undefined,
      getAppStatus: async () => ({}),
      getBackendConnection: async () => ({
        state: 'ready', baseUrl: 'http://127.0.0.1:99', wsUrl: 'ws://127.0.0.1:99/ws/events', token: 'SENTINEL',
      }),
    } as never);
    ws.onopen?.();
    conn.sendControl('start', 'SENTINEL');
    const receive = (type: string, payload: unknown) =>
      ws.onmessage?.({ data: JSON.stringify({ type, payload, ts_ms: 1, seq: 1 }) });
    receive('ask.delta', { ...base, delta: 'SENTINEL' });
    receive('error', { ...base, code: 'PROVIDER_UNREACHABLE', message: 'SENTINEL https://gateway.example' });
    receive('SENTINEL', { text: 'SENTINEL' });
    const { eventLog, lastWsError } = useConnectionStore.getState();
    expect(eventLog).toHaveLength(4);
    expect(eventLog.every((item) => !('raw' in item))).toBe(true);
    expect(JSON.stringify({ eventLog, lastWsError, qas: state().qas })).not.toContain('SENTINEL');
    receive('error', { meeting_id, code: 'NO_UTTERANCE_TO_EXPLAIN', message: 'SENTINEL' });
    expect(state().lastError).toBe('暂无新内容可解释');
    for (const code of ['NO_UTTERANCE_TO_EXPLAIN', 'INTERNAL_ERROR']) {
      const explainNow = async () => { throw Object.assign(new Error('SENTINEL'), { code }); };
      await expect(state().triggerExplainNow(client({ explainNow }))).rejects.not.toThrow('SENTINEL');
      expect(state().lastError).not.toContain('SENTINEL');
    }
  });

  it('W23P04 旧端与未知策略不显示受保护增量，其他区块和带标增量可读，旧终稿不标新核验', () => {
    const segment_id = 'A';
    state().handleSegmentCreated({ ...segment(), status: 'streaming' });
    state().handleExplainDelta({ meeting_id, segment_id, section: 'talk', delta: '可见' });
    for (const policy of [undefined, 'future']) {
      const delta = { meeting_id, delta: '错误金额', citation_policy: policy };
      state().handleExplainDelta({ ...delta, segment_id, section: 'relation' });
      state().handleAskDelta({ ...delta, ask_id });
    }
    expect(state().segments[0].explanation?.sections).toMatchObject({ talk: '可见', relation: '' });
    expect(state().qas).toHaveLength(0);
    state().handleExplainDelta({ meeting_id, segment_id, section: 'relation', citation_policy, delta: '七天 [#2]' });
    state().handleAskDelta({ ...base, citation_policy, delta: '七天 [#2]' });
    expect(state().segments[0].explanation?.sections.relation).toBe('七天 [#2]');
    expect(state().qas[0].answer_md).toBe('七天 [#2]');
    state().handleAskDone({ ...done, citation_policy: undefined });
    panel();
    expect(screen.getByTestId('qa-citation-a-chunk2')).toHaveTextContent('历史引用 [#2]');
  });

  it('原分块缺失、换版或旧预览请求迟到时不展示同名替代文档', async () => {
    const changed = { document: { id: 'doc', version: 'V2', kb_id: 'kb' }, chunks: [{ id: 'chunk1' }] };
    const missing = { document: { ...changed.document, version: 'V1' }, chunks: [] };
    for (const data of [changed, missing]) {
      await state().openCitationPreview(client({ getDocumentDetail: async () => data as never }), citation(1));
      expect(state().rightPreview.data).toBeNull();
      expect(state().rightPreview.error).toContain('失效');
    }
    const bridge = { doc_id: 'doc', chunk_id: 'chunk1' };
    await state().openCitationPreview(client({ getDocumentDetail: async () => changed as never }), bridge);
    expect(state().rightPreview.data).toBeNull();
    const original = { ...changed, document: missing.document };
    await state().openCitationPreview(client({ getDocumentDetail: async () => original as never }), bridge);
    expect(state().rightPreview.error).toContain('无法确定原出处版本');
    const bound = { ...bridge, meeting_id, segment_id: 'A', version: 'V1', kb_id: 'kb' };
    await state().openCitationPreview(client({ getDocumentDetail: async () => original as never }), bound);
    expect(state().rightPreview).toMatchObject({ data: original, highlightChunkId: 'chunk1' });
    const getDocumentDetail = vi.fn(async () => changed as never);
    const api = client({ getDocumentDetail });
    const v1 = citation(1);
    const v2 = { ...v1, version: 'V2' };
    for (const [one, two] of [[v1, v2], [v2, v1]]) {
      const card = segment();
      card.explanation!.citations = [one];
      useMeetingStore.setState({ segments: [card], qas: [{ ...done, status: 'done', citations: [two] }] });
      await state().openCitationPreview(api, bridge);
      expect(state().rightPreview.error).toContain('无法确定原出处版本');
      expect(state().rightPreview.data).toBeNull();
      expect(getDocumentDetail).not.toHaveBeenCalled();
    }
    await state().openCitationPreview(api, v2);
    expect(state().rightPreview.data).toBe(changed);
    const delayed = defer<never>();
    const request = state().openCitationPreview(client({ getDocumentDetail: () => delayed.promise }), citation(1));
    state().closeCitationPreview();
    delayed.resolve(changed as never);
    await request;
    expect(state().rightPreview).toMatchObject({ data: null, error: null });
  });
});

describe('Wave 23 终态与恢复', () => {
  it('历史解释与问答区分候选，失败无残文，已删除出处明确提示', async () => {
    const failed = segment('failed', 2);
    failed.status = 'failed';
    failed.explanation!.sections.talk = '残文';
    failed.explanation!.error_message = 'SENTINEL';
    useConnectionStore.setState({ apiClient: client({
      listMeetings: async () => ({
        items: [{ id: meeting_id, title: '评审', status: 'ended', source_mode: 'mock',
          started_at: '2026-12-01T00:00:00Z', duration_s: 1, speaker_count: 1, segment_count: 2, utterance_count: 2 }],
      } as never),
      getMeetingSegments: async () => [segment(), failed],
      getMeetingQas: async () => [
        { ...done, status: 'done' },
        { ...done, ask_id: 'b', status: 'failed', answer_md: '残文', error_message: 'SENTINEL' },
      ],
      getDocumentDetail: async () => { throw new Error('SENTINEL'); },
    }) });
    render(<HistoryPage />);
    fireEvent.click(await screen.findByTestId('history-tab-explain'));
    expect(await screen.findByTestId('history-citation-A-chunk2')).toHaveTextContent('历史引用 [#2]');
    expect(screen.getByTestId('history-citation-A-chunk1')).toHaveTextContent('检索候选 [#1]');
    expect(screen.getByTestId('history-segment-failed')).not.toHaveTextContent(/残文|SENTINEL/);
    fireEvent.click(screen.getByTestId('history-tab-qa'));
    expect(screen.getByTestId('history-qa-citation-a-chunk1')).toHaveTextContent('检索候选 [#1]');
    expect(screen.getByTestId('history-qa-b')).not.toHaveTextContent(/残文|SENTINEL/);
    fireEvent.click(screen.getByTestId('history-qa-citation-a-chunk2'));
    expect(await screen.findByText(/原出处已失效/)).toBeInTheDocument();
  });

  it('浮窗同屏标注解释和问答的引用，失败清残文并停止转圈', () => {
    state().handleAskDone(done);
    state().handleAskDelta({ ...base, ask_id: 'b', delta: '残文', citation_policy });
    state().handleWsError({ ...base, ask_id: 'b', code: 'EXPLAIN_TIMEOUT', message: '模型响应超时' });
    render(<FloatingOverlayView />);
    expect(screen.getByTestId('floating-citation-A-chunk2')).toHaveTextContent('历史引用 [#2]');
    fireEvent.focus(screen.getByTestId('floating-quick-ask-input'));
    expect(screen.getByTestId('floating-qa-citation-a-chunk1')).toHaveTextContent('检索候选 [#1]');
    expect(screen.getByTestId('floating-qa-citation-a-chunk2')).toHaveTextContent('本段引用 [#2]');
    expect(screen.getByTestId('floating-ask-drawer')).not.toHaveTextContent(/残文|流式回答中/);
    expect(screen.getByTestId('floating-ask-drawer')).toHaveTextContent('模型响应超时');
  });

  it('浮窗核对期间不提前报无命中，零命中本地提示保留模拟标识', () => {
    useMeetingStore.setState({ segments: [{ ...segment(), status: 'streaming', explanation: null }] });
    state().handleAskDone({
      ...done, provider: 'local_rule', model: '', is_mock: true, citations: [],
      answer_md: '知识库中未找到相关内容',
    });
    render(<FloatingOverlayView />);
    const card = screen.getByTestId('floating-segment-A');
    expect(card).toHaveTextContent('正在核对历史出处');
    expect(card).not.toHaveTextContent('知识库中未找到相关内容');
    fireEvent.focus(screen.getByLabelText('快速追问'));
    const drawer = screen.getByTestId('floating-ask-drawer');
    expect(drawer).toHaveTextContent('本地提示');
    expect(drawer).toHaveTextContent('模拟回答');
    expect(drawer).toHaveTextContent('知识库中未找到相关内容');
    expect(drawer).not.toHaveTextContent('流式回答中');
  });

  it('W23D05 先于 202 的检索失败不丢，已展示残片在失败时清空', async () => {
    const pending = defer<AskMeetingQuestionResponse>();
    const sent = state().askQuestion(client({ askMeetingQuestion: () => pending.promise }), question);
    const error = { ...base, code: 'KB_REINDEX_REQUIRED', message: '索引需重建' };
    state().handleWsError(error);
    expect(state().askingQuestion).toBe(true);
    pending.resolve(accepted);
    await sent;
    expect(state().askingQuestion).toBe(false);
    state().handleAskDelta({ ...base, citation_policy, delta: '过期' });
    expect(state().qas).toMatchObject([{ status: 'failed', question, answer_md: '', citations: [], is_mock: true }]);
    state().handleAskDelta({ ...base, ask_id: 'b', citation_policy, delta: '片段' });
    state().handleWsError({ ...error, ask_id: 'b' });
    expect(state().qas[1]).toMatchObject({ status: 'failed', answer_md: '', citations: [] });
    panel();
    expect(screen.getByTestId('qa-failed-a')).toHaveTextContent('索引需重建');
    expect(screen.queryByText('片段')).toBeNull();
  });

  it('W23D06 先于 202 的终稿拒绝迟到增量和错误，按原编号区分候选', async () => {
    const pending = defer<AskMeetingQuestionResponse>();
    const sent = state().askQuestion(client({ askMeetingQuestion: () => pending.promise }), question);
    state().handleAskDone(done);
    state().setAskContext({ selectedText: '新选文', question: '新问题' });
    pending.resolve(accepted);
    await sent;
    state().handleAskDelta({ ...base, delta: '过期', citation_policy });
    state().handleWsError({ ...base, code: 'EXPLAIN_TIMEOUT', message: '过期' });
    state().handleAskDone({ ...done, ask_id: 'b', provider: 'local_rule', model: '', citations: [],
      answer_md: '知识库中未找到相关内容', is_mock: true });
    expect(state().qas[0]).toMatchObject({ status: 'done', answer_md: done.answer_md, is_mock: false });
    expect(state().askDraft).toMatchObject({ question: '新问题', selectedText: '新选文' });
    panel();
    expect(screen.getByTestId('qa-citation-a-chunk2')).toHaveTextContent('本段引用 [#2]');
    expect(screen.getByTestId('qa-citation-a-chunk1')).toHaveTextContent('检索候选 [#1]');
    expect(screen.getByTestId('qa-answer-b')).toHaveTextContent('本地提示');
  });

  it('W23D07 断线重连以短终稿或空失败替换长残片，旧 GET 不盖新事件', async () => {
    const partial: MeetingQaItem = { ...accepted, answer_md: '很长的残片'.repeat(30), citations: done.citations };
    const merged = mergeReconnectQas([partial], [{ ...partial, status: 'done', answer_md: '提示', citations: [] }], meeting_id);
    expect(merged[0]).toMatchObject({ status: 'done', answer_md: '提示', citations: [] });
    expect(mergeReconnectQas([partial], [{ ...partial, status: 'failed' }], meeting_id)[0])
      .toMatchObject({ status: 'failed', answer_md: '', citations: [] });
    const prior = segment();
    const newer = segment();
    newer.explanation!.sections.relation = '新';
    expect(mergeReconnectSegments([newer], [prior], meeting_id, [prior])[0]).toBe(newer);
    state().handleConnectionOpened(1);
    const pending = defer<MeetingQaItem[]>();
    const get = state().loadQas(client({ getMeetingQas: () => pending.promise }), meeting_id);
    state().handleAskDone(done);
    pending.resolve([{ ...partial, status: 'done' }]);
    await get;
    expect(state().qas[0].answer_md).toBe(done.answer_md);
    state().handleConnectionOpened(2);
    panel();
    expect(screen.getByTestId('qa-citation-a-chunk2')).toHaveTextContent('历史引用 [#2]');
  });

  it('W23D08 同段重生成只提交一次，旁窗按相同 ID 复位并在失败时还原旧稿', async () => {
    const regenerateSegment = vi.fn(async () => ({ segment_id: 'A', status: 'streaming' as const }));
    const api = client({ regenerateSegment });
    await Promise.all([state().regenerateSegment(api, 'A'), state().regenerateSegment(api, 'A')]);
    expect(regenerateSegment).toHaveBeenCalledTimes(1);
    useMeetingStore.setState({ segments: [segment()], renderedAttempts: { A: 2 },
      regenerateSnapshots: {}, regeneratePendingClear: {}, regeneratingSegmentIds: {} });
    state().handleSegmentCreated({ ...segment(), status: 'streaming' });
    state().handleExplainDelta({ meeting_id, segment_id: 'A', section: 'talk', attempt: 1, delta: '重生' });
    expect(state().segments[0].explanation?.sections.talk).toBe('重生');
    state().handleWsError({ meeting_id, segment_id: 'A', code: 'EXPLAIN_TIMEOUT', message: '超时' });
    state().handleExplainDelta({ meeting_id, segment_id: 'A', section: 'talk', attempt: 1, delta: '过期' });
    expect(state().segments[0]).toMatchObject({
      status: 'done', raw_text: '原文A', explanation: { feedback: 1, content_md: '旧稿',
        citations: done.citations, sections: { talk: '提议' } },
    });
  });
});

describe('Wave 23 提问来源', () => {
  async function checkFloating(single: boolean) {
    render(<FloatingOverlayView />);
    if (single) {
      fireEvent.click(screen.getByTestId('floating-options-btn'));
      fireEvent.click(screen.getByTestId('floating-layout-single'));
      fireEvent.click(screen.getByTestId('floating-options-btn'));
    }
    fireEvent.click(screen.getByRole('button', { name: question }));
    expect(screen.getByTestId('floating-ask-drawer')).toBeVisible();
    act(() => useMeetingStore.setState({ segments: [segment(), segment('B', 2)] }));
    expect(screen.getByLabelText('清除追问上下文')).toHaveTextContent('原文A');
    fireEvent.click(screen.getByTestId('floating-quick-ask-submit-btn'));
    await waitFor(() => expect(ask).toHaveBeenCalledWith(meeting_id, { question, segment_id: 'A' }));
    expect(ask).toHaveBeenCalledTimes(1);
  }
  it('W23C05 悬浮窗单卡锁定建议所属 A 段', () => checkFloating(true));
  it('W23C06 悬浮窗多卡新增 B 后仍提交 A', () => checkFloating(false));

  it('悬浮窗显示设置不泄露关联段，回到快问时可清除来源并只发问题', async () => {
    render(<FloatingOverlayView />);
    fireEvent.click(screen.getByRole('button', { name: question }));
    fireEvent.click(screen.getByTestId('floating-options-btn'));
    expect(screen.queryByLabelText('清除追问上下文')).toBeNull();
    expect(screen.queryByTestId('floating-ask-drawer')).toBeNull();
    fireEvent.keyDown(window, { key: 'Escape' });
    const input = screen.getByLabelText('快速追问');
    fireEvent.focus(input);
    expect(input).toHaveValue(question);
    expect(screen.getByLabelText('清除追问上下文')).toHaveTextContent('原文A');
    fireEvent.click(screen.getByLabelText('清除追问上下文'));
    fireEvent.click(screen.getByTestId('floating-quick-ask-submit-btn'));
    await waitFor(() => expect(ask).toHaveBeenCalledWith(meeting_id, { question }));
  });

  it('悬浮窗切会后清空草稿并收起问答和已展开的同号出处', () => {
    render(<FloatingOverlayView />);
    fireEvent.click(screen.getByTestId('floating-citation-A-chunk2'));
    expect(screen.getByTestId('floating-citation-inline-chunk2')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: question }));
    const input = screen.getByLabelText('快速追问');
    expect(input).toHaveFocus();
    act(() => {
      state().handleStatusEvent({ meeting_id: 'next', state: 'listening', backend_ready: true,
        ws_connected: true, audio_levels: { mic: 0, loopback: 0 }, error: null });
      useMeetingStore.setState({ hydratedMeetingId: 'next', segments: [{ ...segment(), meeting_id: 'next' }] });
    });
    expect(input).toHaveValue('');
    expect(input).not.toHaveFocus();
    expect(screen.queryByLabelText('清除追问上下文')).toBeNull();
    expect(screen.queryByTestId('floating-ask-drawer')).toBeNull();
    expect(screen.getByTestId('floating-citation-A-chunk2')).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByTestId('floating-citation-inline-chunk2')).toBeNull();
    expect(ask).not.toHaveBeenCalled();
  });

  it('W23C07 主窗原卡只发段号，选文不继承旧段，清除后只发问题', async () => {
    render(<MeetingPage />);
    fireEvent.click(screen.getByTestId('ask-segment-A'));
    act(() => useMeetingStore.setState({ segments: [segment(), segment('B', 2)] }));
    fireEvent.click(screen.getByTestId('quick-ask-capsule-1'));
    await waitFor(() => expect(ask).toHaveBeenCalledWith(meeting_id, { question: '和老逻辑有啥区别', segment_id: 'A' }));
    fireEvent.click(screen.getByTestId('ask-segment-A'));
    act(() => state().setAskContext({ selectedText: '选中的词' }));
    expect(state().askDraft.segmentId).toBeNull();
    fireEvent.click(screen.getByTestId('clear-ask-context-btn'));
    const input = screen.getByTestId('bottom-ask-input');
    fireEvent.change(input, { target: { value: question } });
    fireEvent.keyDown(input, { key: 'Enter' });
    await waitFor(() => expect(ask).toHaveBeenLastCalledWith(meeting_id, { question }));
  });

  it('W23C08 切会清除来源，旧响应、跨会段和删会后的事件均不复活', async () => {
    const pending = defer<AskMeetingQuestionResponse>();
    state().setAskContext({ question, segmentId: 'A' });
    const post = state().askQuestion(client({ askMeetingQuestion: () => pending.promise }));
    state().handleStatusEvent({ meeting_id: 'next', state: 'listening', backend_ready: true,
      ws_connected: true, audio_levels: { mic: 0, loopback: 0 }, error: null });
    pending.resolve(accepted);
    await post;
    state().handleAskDone(done);
    expect(state().askDraft).toMatchObject({ question: '', selectedText: null, segmentId: null });
    await expect(state().askQuestion(client({ askMeetingQuestion: ask }), question, { segmentId: 'A' })).rejects.toThrow();
    expect(ask).not.toHaveBeenCalled();
    state().forgetDeletedMeeting('next');
    state().handleAskDone({ ...done, meeting_id: 'next' });
    expect(state().qas).toEqual([]);
  });
});

describe('Wave 23-R1 跨会议、预览与合并段', () => {
  const idle = { state: 'idle' as const, meeting_id: null, backend_ready: true, ws_connected: true,
    audio_levels: { loopback: 0, mic: 0 }, error: null };
  function history(id: string, fail = false) {
    return client({
      getCurrentMeeting: async () => ({ meeting: { id, title: id, status: 'ended', kb_ids: [id] } } as never),
      getMeetingSegments: async () => {
        if (fail) throw new Error('offline');
        return [];
      },
      getMeetingUtterances: async () => [],
      getMeetingQas: async () => [{ ...done, meeting_id: id, status: 'done' }] as MeetingQaItem[],
    });
  }
  it.each([['A', false], ['B', false], ['B', true]] as const)('B02 idle A → %s，补拉失败 %s', async (id, fail) => {
    state().reset();
    state().handleConnectionOpened(1);
    state().handleStatusEvent(idle);
    await state().hydrateCurrentMeeting(history('A'));
    state().setAskContext({ question: '旧问题', selectedText: '旧选文' });
    const epoch = state().meetingEpoch;
    state().handleConnectionLost();
    state().handleConnectionOpened(2);
    state().handleStatusEvent(idle);
    await state().reconcileAfterReconnect(idle, history(id, fail), { meetingId: 'A', meetingState: 'idle' });
    expect(state().meetingId).toBe(id);
    expect(state().qas.every((q) => q.meeting_id === id)).toBe(true);
    expect(state().askDraft.selectedText).toBe(id === 'A' ? '旧选文' : null);
    expect(state().meetingEpoch > epoch).toBe(id !== 'A');
    if (fail) {
      expect(state().reconnectSync.phase).toBe('error');
      await state().retryReconnectSync(history(id));
      expect(state().reconnectSync.phase).toBe('done');
    }
    const submit = vi.fn(async () => ({ ...accepted, meeting_id: id }));
    state().setAskDraftQuestion('新问题');
    await state().askQuestion(client({ askMeetingQuestion: submit }));
    expect(submit).toHaveBeenCalledWith(id, id === 'A'
      ? { question: '新问题', selected_text: '旧选文' } : { question: '新问题' });
  });

  it('H05 原消息、旧版、错会、错记录都不借主窗唯一新版', async () => {
    const v2 = { ...citation(1), version: 'V2' };
    useMeetingStore.setState({ segments: [], qas: [{ ...done, status: 'done', citations: [v2] } as MeetingQaItem] });
    const getDocumentDetail = vi.fn(async () => ({
      document: { id: 'doc', kb_id: 'kb', version: 'V2' }, chunks: [{ id: 'chunk1' }],
    } as never));
    const api = client({ getDocumentDetail });
    const ids = { doc_id: 'doc', chunk_id: 'chunk1' };
    const record = { ...ids, meeting_id, ask_id, kb_id: 'kb', version: 'V2' };
    for (const wrong of [ids, { ...record, version: 'V1' }, { ...record, meeting_id: 'other' },
        { ...record, ask_id: 'other' }, { ...record, segment_id: 'A' }]) {
      expect(await state().openCitationPreview(api, wrong)).toBeNull();
    }
    expect(getDocumentDetail).not.toHaveBeenCalled();
    expect(await state().openCitationPreview(api, record)).toBeTruthy();
  });

  it('M01 同会合并段替换此前补拉的待处理段，反序旧 GET 不复活', async () => {
    const pending = [3, 4, 5, 8].map((n) => ({
      ...segment('s' + n, n), status: 'pending' as const, utterance_ids: [String(n)], explanation: null,
    }));
    useMeetingStore.setState({ segments: pending });
    const late = defer<MeetingSegment[]>();
    const request = state().loadSegments(client({ getMeetingSegments: () => late.promise }), meeting_id);
    const merged = { ...segment('s3', 3), is_merged: true, utterance_ids: ['3', '4', '5', '6'] };
    state().handleSegmentCreated({ ...merged, status: 'streaming' });
    state().handleExplainDone({ ...merged.explanation!, meeting_id, attempt: 1 });
    late.resolve(pending);
    await request;
    expect(state().segments.map(s => s.segment_id)).toEqual(['s3', 's8']);
    await state().loadSegments(client({ getMeetingSegments: async () => [merged, pending[3]] }), meeting_id);
    expect(state().segments.map(s => s.segment_id)).toEqual(['s3', 's8']);
    expect(state().segments[0].status).toBe('done');
  });
});

it('H05 浮窗问答只发送精确来源身份，主窗在读取期间也校验归属', async () => {
  const openMainCitation = vi.fn().mockResolvedValue(undefined);
  vi.stubGlobal('copilotBridge', { openMainCitation });
  state().handleAskDone(done);
  const view = render(<FloatingOverlayView />);
  fireEvent.focus(screen.getByTestId('floating-quick-ask-input'));
  fireEvent.click(screen.getByTestId('floating-qa-citation-a-chunk2'));
  const message = { meeting_id, ask_id, doc_id: 'doc', chunk_id: 'chunk2', version: 'V1', kb_id: 'kb' };
  expect(openMainCitation).toHaveBeenCalledWith(message);
  view.unmount();
  const pending = defer<never>();
  const request = state().openCitationPreview(client({ getDocumentDetail: () => pending.promise }), message, 'overlay');
  useMeetingStore.setState({ qas: [] });
  pending.resolve({ document: { id: 'doc', kb_id: 'kb', version: 'V1' }, chunks: [{ id: 'chunk2' }] } as never);
  expect(await request).toBeNull();
  expect(state().rightPreview.error).toContain('失效');
});

it('B02 草稿所属会话代次已失效时，即使段号仍在也不能发送', async () => {
  state().setAskContext({ question: 'A', selectedText: 'A' });
  useMeetingStore.setState({ meetingEpoch: state().meetingEpoch + 1 });
  await expect(state().askQuestion(client({ askMeetingQuestion: ask }))).rejects.toThrow('原会议已切换');
  expect(ask).not.toHaveBeenCalled();
});

it('M01 合并不能吞掉重生成原稿、覆盖不全或未标识的待处理项', () => {
  const merged = { ...segment('s3', 3), is_merged: true, utterance_ids: ['u', 'v'] };
  const again = { ...segment('s4', 4), status: 'pending' as const };
  const partial = { ...again, segment_id: 's5', seq_num: 5, utterance_ids: ['u', 'w'], explanation: null };
  const unknown = { ...partial, segment_id: 's6', seq_num: 6, utterance_ids: [] };
  const old = [again, partial, unknown];
  const result = mergeReconnectSegments(old, [merged], meeting_id);
  expect(result).toEqual([
    { ...merged, explanation: { ...merged.explanation, error_message: null, liveCitationPolicy: undefined } },
    ...old,
  ]);
});

it('B02 原会已删除且没有最近会议时，清除选文和旧问答，不能重发', async () => {
  state().handleConnectionOpened(1);
  state().handleAskDone(done);
  useMeetingStore.setState({ meetingState: 'idle', activeMeetingId: null });
  state().setAskContext({ question: '旧问题', selectedText: '旧选文' });
  state().handleConnectionLost();
  state().handleConnectionOpened(2);
  const idle = { state: 'idle' as const, meeting_id: null, backend_ready: true, ws_connected: true,
    audio_levels: { loopback: 0, mic: 0 }, error: null };
  state().handleStatusEvent(idle);
  await state().reconcileAfterReconnect(idle,
    client({ getCurrentMeeting: async () => ({ meeting: null }) }),
    { meetingId: meeting_id, meetingState: 'idle' });
  expect(state().askDraft.selectedText).toBeNull();
  expect(state().qas).toEqual([]);
  expect(state().meetingId).toBeNull();
  expect(ask).not.toHaveBeenCalled();
});

describe('UI v2 与 Wave 23 的双窗边界', () => {
  it.each(['主窗口', '悬浮窗'])('%s 切回标准档不把简洁稿的检索候选说成零命中', (windowName) => {
    const card = segment();
    const exp = card.explanation!;
    exp.verbosity = 'concise';
    exp.sections.relation = '';
    exp.sections.logic = '';
    useMeetingStore.setState({ segments: [card] });
    useSettingsStore.getState().updateExplain({ verbosity: 'concise' });
    render(windowName === '主窗口' ? <MeetingPage /> : <FloatingOverlayView />);
    act(() => useSettingsStore.getState().updateExplain({ verbosity: 'standard' }));
    expect(screen.getByText('简洁模式未生成历史关系')).toBeVisible();
    expect(screen.queryByText('知识库中未找到相关内容')).toBeNull();
    expect(screen.getByText('检索候选 [#2]')).toBeVisible();
  });

  it('简洁稿切换到标准档后，复制内容与界面同样区分未生成、无命中与候选', () => {
    const card = segment();
    const exp = card.explanation!;
    exp.verbosity = 'concise';
    exp.sections.relation = '';
    const copied = buildExplanationMarkdown(card, 'standard');
    expect(copied).toContain('简洁模式未生成历史关系');
    expect(copied).not.toContain('知识库中未找到相关内容');
    expect(copied).toContain('检索候选 [#2]');
    exp.sections.relation = '过期结果 [#2]';
    expect(buildExplanationMarkdown(card, 'standard')).not.toContain('历史引用');
  });

  it('WS 断线时 REST 仍在线，快捷问题、建议、回车和按钮均不提交，重连后手动发出原草稿', async () => {
    render(<MeetingPage />);
    fireEvent.click(screen.getByTestId('ask-segment-A'));
    const input = screen.getByTestId('bottom-ask-input');
    fireEvent.change(input, { target: { value: '草稿' } });
    act(() => useConnectionStore.setState({ wsState: 'disconnected' }));
    fireEvent.keyDown(input, { key: 'Enter' });
    for (const button of [
      screen.getByTestId('quick-ask-capsule-1'),
      screen.getByTestId('bottom-ask-submit-btn'),
      screen.getByText(question).closest('button')!,
    ]) {
      expect(button).toBeDisabled();
      fireEvent.click(button);
    }
    expect(ask).not.toHaveBeenCalled();
    act(() => useConnectionStore.setState({ wsState: 'connected' }));
    expect(input).toHaveValue('草稿');
    expect(ask).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('bottom-ask-submit-btn'));
    await waitFor(() => expect(ask).toHaveBeenCalledWith(meeting_id, { question: '草稿', segment_id: 'A' }));
  });

  it('浮窗调整详略仅基于主窗最新配置，绝不回写旧发送目标', async () => {
    const current = structuredClone(DEFAULT_APP_SETTINGS);
    current.llm.primary_profile_id = 'new-local';
    current.embedding.base_url = 'http://127.0.0.1:11434';
    const methods: string[] = [];
    const api = new LocalCoreApiClient({
      baseUrl: 'http://127.0.0.1:1234', token: 'mock',
      fetchFn: async (_, init) => {
        methods.push(init!.method!);
        return new Response(init!.body ?? JSON.stringify(current));
      },
    });
    const request = vi.fn((_name: string, operation: () => Promise<unknown>) => operation());
    vi.stubGlobal('navigator', { locks: { request } });
    useConnectionStore.setState({ apiClient: api });
    render(<FloatingOverlayView />);
    fireEvent.click(screen.getByTestId('floating-options-btn'));
    fireEvent.click(screen.getByTestId('floating-verbosity-detailed'));
    await waitFor(() => expect(useSettingsStore.getState().settings.explain.verbosity).toBe('detailed'));
    expect(methods).toEqual(['GET', 'PUT']);
    expect(request).toHaveBeenCalledTimes(1);
    expect(useSettingsStore.getState().settings).toEqual({
      ...current, explain: { ...current.explain, verbosity: 'detailed' },
    });
  });
});
