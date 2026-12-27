import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { HistoryMeetingItem, KbDocumentSummary, KnowledgeBaseSummary, MeetingUtterance } from '../src/types/contract';
import { LocalCoreApiClient } from '../src/services/apiClient';
import ReviewWorkspace from '../src/review/ReviewWorkspace';
import { analyze } from '../src/review/report';
import { ReviewResults } from '../src/review/ReviewResults';
import { runAnalysis } from '../src/review/run';
import {
  eligibleMeeting, readSnapshot, checkSnapshot, type ReviewScope, type ReviewSnapshot,
} from '../src/review/sources';

function fixture() {
  const meeting = (id: string, day: number): HistoryMeetingItem => ({
    id, status: 'ended', source_mode: 'live', title: '评审' + day,
    started_at: '2025-02-0' + day + 'T10:00:00Z', ended_at: '2025-02-0' + day + 'T11:00:00Z',
    duration_s: 3600, utterance_count: 2, speaker_count: 1, has_summary: false, segment_count: 0,
  });
  const current = { ...meeting('now', 2), offset: 0 };
  const prior = { ...meeting('then', 1), offset: 0 };
  const future = { ...meeting('later', 3), offset: 0 };
  const meetings = [current, prior, future];
  const doc: KbDocumentSummary = {
    id: 'D', kb_id: 'kb', version: 'V1', filename: '退款.md', updated_at: '1', created_at: '0',
    enabled: true, status: 'ready', chunk_count: 1, file_ext: '.md', file_size: 42, error_message: '',
  };
  const document = {
    document: { ...doc }, content_md: '仅使用分块',
    chunks: [{ id: 'C', chunk_index: 0, heading_path: '退款规定', content: '退款期限为7天。', char_count: 9 }],
  };
  const texts = {
    now: ['退款期限改为14天。', '待确认，退款期限是否包含节假日？'],
    then: ['已决定，退款期限为7天。', '历史材料不应该出现在新需求中。'],
  };
  const speech = (id: string): MeetingUtterance[] => texts[id as keyof typeof texts].map((text, i) => ({
    meeting_id: id, utterance_id: 'u' + i, speaker_id: 'spk', channel: 'loopback', speaker_name: '甲',
    start_ms: i * 1000, end_ms: i * 1000 + 1000, text, speaker_color: '#111',
  }));
  const api = {
    listMeetings: vi.fn(async () => ({ items: meetings, total: meetings.length })),
    getMeetingUtterances: vi.fn(async (id: string, _signal?: AbortSignal) => speech(id)),
    listKnowledgeBases: vi.fn(async () => ({
      items: [{ id: 'kb', enabled: true, name: '售后' } as KnowledgeBaseSummary],
      active_embedding: {} as never,
    })),
    listKbDocuments: vi.fn(async () => [{ ...doc }]),
    getDocumentDetail: vi.fn(async (_docId: string, _signal?: AbortSignal) => document),
  };
  const scope: ReviewScope = { current, prior: [prior], documents: [doc], topic: '退款期限' };
  const props = { api, meetings, total: meetings.length, selectedId: current.id, onJump: vi.fn() };
  return { api, props, current, prior, future, document, doc, scope, speech, texts };
}

const signal = () => new AbortController().signal;

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe('Wave 24–27 资料边界', () => {
  it('B2 报告预算含折叠项，超限拒绝整份结果',()=>{
    const { scope }=fixture();
    const row = { id:'u',utteranceId:'u',meetingId:'now',meetingTitle:'m',startedAt:scope.current.started_at!,
      speaker:'x',startMs:1,text:'退款权限如何设置？'.repeat(20000) };
    const snapshot = {scope:{...scope,topic:'退款',prior:[],documents:[]},baseline:[],speeches:[row]};
    expect(()=>analyze(snapshot)).toThrow(RangeError);
    const many = Array.from({length:3000},(_,i)=>({...row,id:'u'+i,startMs:i,text:'决定会员提交'+i+'元退款时显示超限。'}));
    expect(()=>analyze({...snapshot,speeches:many})).toThrow(RangeError);
  },15000);
  it('多条候选超限与确实无匹配分开提示', async () => {
    const { api, scope, document } = fixture();
    document.chunks[0].content = Array.from({ length: 9 }, (_, i) => '退款期限为' + (i + 1) + '天。').join('');
    const snapshot = await readSnapshot(api, scope, signal());
    const sources = new Map([...snapshot.speeches, ...snapshot.baseline].map(s => [s.id, s] as const));
    render(<ReviewResults result={{ snapshot, sources, ...analyze(snapshot) }} inspect={vi.fn()} copy={vi.fn()} />);
    expect(screen.getByRole('status')).toHaveTextContent('候选条款过多');
    expect(screen.getByRole('status')).not.toHaveTextContent('未匹配到');
  });

  it('把明确的未决事项和单纯没有配对答复的问句分别展示', async () => {
    const { api, scope, texts } = fixture();
    texts.now = ['待确认，退款期限是否包含节假日？', '退款期限从何时起算？'];
    const snapshot = await readSnapshot(api, scope, signal());
    const sources = new Map([...snapshot.speeches, ...snapshot.baseline].map(s => [s.id, s] as const));
    render(<ReviewResults result={{ snapshot, sources, ...analyze(snapshot) }} inspect={vi.fn()} copy={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: '决策追踪' }));
    const pending = screen.getByRole('region', { name: '未决问题' });
    expect(pending).toHaveTextContent('节假日');
    expect(pending).not.toHaveTextContent('何时起算');
    const extra=screen.getByRole('button',{name:/其他问句 · 1/});
    expect(extra).toHaveAttribute('aria-expanded','false');
    fireEvent.click(extra);
    expect(screen.getByRole('region', { name: '其他问句' })).toHaveTextContent('何时起算');
    fireEvent.click(screen.getByRole('button', { name: '会前准备' }));
    const brief = screen.getByRole('region', { name: '会前提纲' });
    expect(brief).toHaveTextContent('节假日');
    expect(brief).not.toHaveTextContent('何时起算');
  });

  it('B2-02 主列表与疑似关联分别计数，可定位问答双方',async()=>{
    const {api,scope,texts}=fixture();
    texts.now=['待确认，会员是否支持退款？','会员支持退款。','访客允许下载吗？','访客允许下载。','订单是否允许退款？','确认订单不允许退款。','发票何时开具？'];
    scope.current.utterance_count=texts.now.length;
    scope.topic='';
    scope.prior=[];
    const snapshot=await readSnapshot(api,scope,signal());
    const sources=new Map([...snapshot.speeches,...snapshot.baseline].map(s=>[s.id,s] as const));
    const inspect=vi.fn();
    render(<ReviewResults result={{snapshot,sources,...analyze(snapshot)}} inspect={inspect} copy={vi.fn()}/>);
    viewTab('决策追踪');
    expect(screen.getByRole('region',{name:'未决问题'})).toHaveTextContent('未决问题1');
    expect(screen.getByRole('region',{name:'问题与答复'})).toHaveTextContent('问题与答复1');
    expect(screen.getByRole('button',{name:'其他问句 · 1'})).toHaveAttribute('aria-expanded','false');
    const show=screen.getByRole('button',{name:'疑似答复 · 2'});
    fireEvent.click(show);
    const links=within(screen.getByRole('region',{name:'疑似答复'})).getAllByRole('button',{name:/评审2/});
    fireEvent.click(links[0]);fireEvent.click(links[1]);
    expect(inspect.mock.calls.map(args=>args[0].text)).toEqual(texts.now.slice(0,2));
    fireEvent.click(show);
    expect(show).toHaveAttribute('aria-expanded','false');
    expect(screen.getByRole('region',{name:'未决问题'})).toHaveTextContent('未决问题1');
  });

  it('已选文档但未命中条款时说明整页结果的证据边界', async () => {
    const { api, scope, document } = fixture();
    document.chunks[0].content = '员工年假按自然年计算。';
    const snapshot = await readSnapshot(api, scope, signal());
    const sources = new Map([...snapshot.speeches, ...snapshot.baseline].map(s => [s.id, s] as const));
    render(<ReviewResults result={{ snapshot, sources, ...analyze(snapshot) }} inspect={vi.fn()} copy={vi.fn()} />);
    expect(screen.getByRole('status').textContent).toContain('未匹配到可直接对照的文档条款');
  });

  it.each([
    { source_mode: 'replay' }, { source_mode: 'mock' }, { status: 'paused' }, { status: 'active' },
    { ended_at: null }, { started_at: '2025-02-01T10:00:00' }, { started_at: '2025-02-30T10:00:00Z' },
    { started_at: '2099-02-02T10:00:00Z', ended_at: '2099-02-02T11:00:00Z' },
    { ended_at: '2025-02-01T11:00:00Z' }, { ended_at: '2099-02-02T11:00:00Z' },
  ])('无效会议不进入候选 %o', row => {
    expect(eligibleMeeting({ ...fixture().current, ...row })).toBe(false);
  });

  it('使用显式范围，按完整复合 ID 绑定原话，同 ID 不串会', async () => {
    const { api, scope } = fixture();
    const request = signal();
    const snapshot = await readSnapshot(api, scope, request);
    const { decisions, review } = analyze(snapshot);
    expect(decisions.timeline.map(e => e.state)).toEqual(['superseded', 'current', 'uncertain']);
    expect(decisions.timeline[1].sourceIds).toEqual([snapshot.speeches[0].id, snapshot.speeches[2].id]);
    expect(review.changes[0].before).toContain('7天');
    expect(review.changes[0].after).toContain('14天');
    expect(review.changes[0].sourceIds).toContain(snapshot.baseline[0].id);
    expect(JSON.stringify(review)).not.toContain('历史材料');
    expect(api.getMeetingUtterances.mock.calls).toEqual([['then', request], ['now', request]]);
    expect(api.getDocumentDetail.mock.calls).toEqual([['D', request]]);
  });

  it('无对照时不查询任何文档或历史会议，不擅自补旧值', async () => {
    const { api, scope } = fixture();
    const request = signal();
    const result = analyze(await readSnapshot(api, { ...scope, prior: [], documents: [] }, request));
    expect(api.getMeetingUtterances.mock.calls).toEqual([['now', request]]);
    expect(api.getDocumentDetail).not.toHaveBeenCalled();
    expect(api.listKnowledgeBases).not.toHaveBeenCalled();
    expect(result.review.changes[0].before).toBeUndefined();
    expect(result.review.changes[0].detail).toContain('未查询');
  });

  it('空主题、未来范围、重复选择与超限在读取正文前拒绝', async () => {
    const { api, scope, prior, future } = fixture();
    for (const invalid of [{ topic: ' ' }, { prior: [future] }, { prior: [prior, prior] },
      { prior: Array(8).fill(prior) }, { documents: [scope.documents[0], scope.documents[0]] }]) {
      await expect(readSnapshot(api, { ...scope, ...invalid }, signal())).rejects.toThrow();
    }
    expect(api.getMeetingUtterances).not.toHaveBeenCalled();
    expect(api.getDocumentDetail).not.toHaveBeenCalled();
  });

  it.each([{ meeting_id: 'foreign' }, { utterance_id: 'u1' }, { is_mock: true }, { start_ms: -1 }])(
    '不完整或错会的定稿不能作为依据 %o', async invalid => {
      const { api, speech, scope } = fixture();
      const rows = speech('then');
      Object.assign(rows[0], invalid);
      api.getMeetingUtterances.mockResolvedValueOnce(rows);
      await expect(readSnapshot(api, scope, signal())).rejects.toThrow();
      expect(api.getDocumentDetail).not.toHaveBeenCalled();
    });

  it('拒绝读取期间失效的资料，终止后不再继续收集', async () => {
    const { api, props, scope } = fixture();
    api.listMeetings.mockResolvedValueOnce({ items: props.meetings, total: 3 }).mockResolvedValueOnce({ items: [], total: 0 });
    await expect(readSnapshot(api, scope, signal())).rejects.toThrow();
    const job = new AbortController();
    job.abort();
    api.getMeetingUtterances.mockClear();
    await expect(readSnapshot(api, scope, job.signal)).rejects.toThrow();
    expect(api.getMeetingUtterances).not.toHaveBeenCalled();
  });

  it('超过预算明确报错，不交付截断的分析', async () => {
    const { api, scope, texts } = fixture();
    texts.now[1] = '大'.repeat(240_001);
    await expect(readSnapshot(api, scope, signal())).rejects.toThrow(/24 万字符/);
  });
  it('B2-06 同一选区核 8 场和 3 份文档，第九场或第四份文档不查正文',async()=>{
    const {api,scope,prior,doc,document,speech}=fixture();
    scope.prior=Array.from({length:7},(_,n)=>({...prior,id:'before'+n}));
    scope.documents=Array.from({length:3},(_,n)=>({...doc,id:'doc'+n}));
    const items=[scope.current,...scope.prior];
    api.listMeetings.mockResolvedValue({items,total:items.length});
    api.listKbDocuments.mockResolvedValue(scope.documents);
    api.getMeetingUtterances.mockImplementation(async id=>speech('now').map(row=>({...row,meeting_id:id})));
    api.getDocumentDetail.mockImplementation(async id=>({...document,document:{...doc,id}}));
    const data=await readSnapshot(api,scope,signal());
    expect(data.speeches).toHaveLength(16);
    expect(data.baseline).toHaveLength(3);
    api.getMeetingUtterances.mockClear();
    api.getDocumentDetail.mockClear();
    await expect(readSnapshot(api,{...scope,prior:[...scope.prior,prior]},signal())).rejects.toThrow();
    await expect(readSnapshot(api,{...scope,documents:[...scope.documents,doc]},signal())).rejects.toThrow();
    expect(api.getMeetingUtterances).not.toHaveBeenCalled();
    expect(api.getDocumentDetail).not.toHaveBeenCalled();
  });
  it('B2-06 恰好 24 万字转写及总计 60 万字通过，分别增加一字拒绝',async()=>{
    const {api,scope,texts,document}=fixture();
    scope.prior=[];
    texts.now=['字'.repeat(120000),'甲'.repeat(120000)];
    document.chunks[0].content='文'.repeat(360000);
    expect((await readSnapshot(api,scope,signal())).baseline).toHaveLength(1);
    document.chunks[0].content+='字';
    await expect(readSnapshot(api,scope,signal())).rejects.toThrow(/60 万字符/);
    document.chunks[0].content='文';
    texts.now[0]+='乙';
    await expect(readSnapshot(api,scope,signal())).rejects.toThrow(/24 万字符/);
  });

  it.each(['单会', '多会', '单文档', '多文档'])('清单已有数量时提前拒绝超限，%s', async mode => {
    const { api, scope } = fixture();
    if (mode === '单会') scope.current.utterance_count = 6001;
    if (mode === '多会') scope.current.utterance_count = 5999;
    if (mode === '单文档') scope.documents[0].chunk_count = 401;
    if (mode === '多文档') scope.documents.push({ ...scope.documents[0], id: 'd2', chunk_count: 400 });
    await expect(readSnapshot(api, scope, signal())).rejects.toThrow(/6,000 句|400 个片段/);
    expect(api.listMeetings).not.toHaveBeenCalled();
    expect(api.getMeetingUtterances).not.toHaveBeenCalled();
    expect(api.getDocumentDetail).not.toHaveBeenCalled();
  });

  it('恰好达到句数与分块数限制时仍复核实际数量和正文长度', async () => {
    const { api, scope, document, speech } = fixture();
    scope.current.utterance_count = 5998;
    scope.documents[0].chunk_count = document.document.chunk_count = 400;
    document.chunks = Array.from({ length: 400 }, (_, i) => ({ ...document.chunks[0], id: 'c' + i, chunk_index:i }));
    const rows = Array.from({ length: 5998 }, (_, i) => ({ ...speech('now')[0], utterance_id: 'u' + i }));
    api.getMeetingUtterances.mockImplementation(async id => id === 'now' ? rows : speech(id));
    const snapshot = await readSnapshot(api, scope, signal());
    expect(snapshot.speeches).toHaveLength(6000);
    expect(snapshot.baseline).toHaveLength(400);
    rows.push({ ...rows[0], utterance_id: 'unexpected' });
    await expect(readSnapshot(api, scope, signal())).rejects.toThrow(/失效|变更/);
    rows.pop();
    document.chunks[0].content = '大'.repeat(600_001);
    await expect(readSnapshot(api, scope, signal())).rejects.toThrow(/60 万字符/);
  });

  it.each(['/meetings', '/kbs', '/kbs/kb/documents', '/meetings/then/utterances', '/documents/D'])(
    '真实客户端将同一取消信号传给 %s，取消后停止解析与读取', async path => {
      const { scope, props, speech, document } = fixture();
      const controller = new AbortController();
      const payloads = new Map<string, unknown>([
        ['/meetings', { items: props.meetings, total: props.total }],
        ['/kbs', { items: [{ id: 'kb', enabled: true }] }],
        ['/kbs/kb/documents', scope.documents],
        ['/meetings/then/utterances', speech('then')],
        ['/meetings/now/utterances', speech('now')],
        ['/documents/D', document],
      ]);
      const parsed = vi.fn();
      const paths: string[] = [];
      const api = new LocalCoreApiClient({
        baseUrl: 'http://127.0.0.1:1', token: 'synthetic',
        fetchFn: async (url, init) => {
          const endpoint = new URL(String(url)).pathname.replace('/api/v1', '');
          paths.push(endpoint);
          expect(init?.method).toBe('GET');
          expect(init?.signal).toBe(controller.signal);
          if (path === endpoint) {
            controller.abort();
            return { ok: true, json: parsed } as unknown as Response;
          }
          return Response.json(payloads.get(endpoint));
        },
      });
      await expect(readSnapshot(api, scope, controller.signal)).rejects.toMatchObject({ name: 'AbortError' });
      expect(paths.at(-1)).toBe(path);
      expect(parsed).not.toHaveBeenCalled();
    });

  it('取消正在等待中的 GET 仍保留 AbortError，并且不会再发送已取消的请求', async () => {
    const controller = new AbortController();
    const fetchFn = vi.fn((_url: RequestInfo | URL, init?: RequestInit) => new Promise<Response>((_, reject) => {
      init!.signal!.addEventListener('abort', () => reject(init!.signal!.reason), { once: true });
    }));
    const api = new LocalCoreApiClient({ baseUrl: 'http://127.0.0.1:1', token: 'synthetic', fetchFn });
    const sent = api.getMeetingUtterances('now', controller.signal);
    controller.abort();
    await expect(sent).rejects.toMatchObject({ name: 'AbortError' });
    await expect(api.getDocumentDetail('d', controller.signal)).rejects.toMatchObject({ name: 'AbortError' });
    expect(fetchFn).toHaveBeenCalledTimes(1);
  });

  it.each([{ id: 'other' }, { kb_id: 'other' }, { version: 'V2' }, { enabled: false }, { status: 'failed' },
    { updated_at: 'later' }, { chunk_count: 2 }])('文档失效不打开相似内容 %o', async patch => {
    const { api, document, scope } = fixture();
    const snapshot = await readSnapshot(api, scope, signal());
    Object.assign(document.document, patch);
    await expect(checkSnapshot(api, snapshot, signal())).rejects.toThrow();
  });

  it('同一版本的分块和原话被换掉时也拒绝', async () => {
    const { api, document, scope, texts } = fixture();
    const snapshot = await readSnapshot(api, scope, signal());
    document.chunks[0].content = '替代文本';
    await expect(checkSnapshot(api, snapshot, signal())).rejects.toThrow();
    document.chunks[0].content = snapshot.baseline[0].text;
    texts.then[0] = '替代原句';
    await expect(checkSnapshot(api, snapshot, signal())).rejects.toThrow();
  });
});

class ScriptWorker {
  onmessage?: (event: { data: ReturnType<typeof analyze> }) => void;
  terminate = vi.fn();
  postMessage(snapshot: ReviewSnapshot) {
    queueMicrotask(() => this.onmessage?.({ data: analyze(snapshot) }));
  }
}

async function configure() {
  const data = fixture();
  vi.stubGlobal('Worker', ScriptWorker);
  const view = render(<ReviewWorkspace {...data.props} />);
  fireEvent.change(screen.getByLabelText(/需求关键词/), { target: { value: '退款期限' } });
  fireEvent.change(screen.getByLabelText(/关联早期会议/), { target: { value: 'then' } });
  await screen.findByRole('option', { name: '售后' });
  fireEvent.change(screen.getByLabelText(/对照文档 ·/), { target: { value: 'kb' } });
  await screen.findByRole('option', { name: '退款.md · V1' });
  fireEvent.change(screen.getByLabelText('选择对照文档'), { target: { value: 'D' } });
  return { ...data, view };
}

const submit = () => fireEvent.click(screen.getByRole('button', { name: '生成评审草稿' }));
const viewTab = (name: string) => fireEvent.click(screen.getByRole('button', { name }));

describe('评审工作区的交互', () => {
  it.each(['ok','meeting','version'])('B2-05 复制合并项先核全选区 %s',async mode=>{
    const writeText=vi.fn().mockResolvedValue(undefined);
    const old=Object.getOwnPropertyDescriptor(navigator,'clipboard');
    Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText}});
    try {
      const {texts,doc,api}=await configure();
      texts.now=['决定会员提交101元退款时显示超限。','决定会员提交101元退款时显示超限。'];
      fireEvent.change(screen.getByLabelText(/需求关键词/),{target:{value:'退款'}});
      submit();await screen.findByText('需求对照');viewTab('研发与测试');
      const group=within(screen.getByRole('region',{name:'可判定用例'}));
      expect(group.getAllByRole('button',{name:/评审2/})).toHaveLength(2);
      if(mode==='version') doc.version='V3';
      if(mode==='meeting') api.listMeetings.mockResolvedValue({items:[],total:0});
      fireEvent.click(group.getByRole('button',{name:'复制草稿'}));
      if(mode==='ok'){
        await waitFor(()=>expect(writeText).toHaveBeenCalledOnce());
        const text=writeText.mock.calls[0][0];
        expect(text.match(/出处　评审2/g)).toHaveLength(2);
        expect(text).toMatch(/验收草稿.*\n前提　会员\n操作　提交101元退款\n预期　显示超限/);
        expect(text).not.toMatch(/退款.md|评审1|记忆/);
      } else {
        expect(await screen.findByRole('alert')).toHaveTextContent('已清除草稿');
        expect(writeText).not.toHaveBeenCalled();
      }
    } finally {
      if(old) Object.defineProperty(navigator,'clipboard',old);
      else Reflect.deleteProperty(navigator,'clipboard');
    }
  });
  it('B2-04 弱线索仅展开后展示，换版后不打开', async()=>{
    const {document,doc}=await configure();
    document.chunks[0].content='退款期限明确规定为7天。';
    submit();
    const button=await screen.findByRole('button',{name:/可能相关，需核对 · 1/});
    expect(button).toHaveAttribute('aria-expanded','false');
    expect(screen.queryByText(/明确规定为7天/)).toBeNull();
    fireEvent.click(button);
    expect(await screen.findByText(/明确规定为7天/)).toBeVisible();
    doc.version='V2';
    fireEvent.click(screen.getAllByRole('button',{name:/退款.md/})[0]);
    expect(await screen.findByRole('alert')).toHaveTextContent('已清除草稿');
  });
  it('B2-04 首次展开前换版不展示弱线索原文',async()=>{
    const {document,doc}=await configure();
    document.chunks[0].content='退款期限明确规定为7天。';
    submit();
    const button=await screen.findByRole('button',{name:/可能相关，需核对 · 1/});
    doc.version='V2';
    fireEvent.click(button);
    expect(await screen.findByRole('alert')).toHaveTextContent('已清除草稿');
    expect(screen.queryByText(/明确规定为7天/)).toBeNull();
  });
  it('B2-05 缺项列为建议，剪贴板拒绝时显示提示',async()=>{
    const writeText=vi.fn().mockRejectedValue(new Error('denied'));
    const old=Object.getOwnPropertyDescriptor(navigator,'clipboard');
    Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText}});
    try {
      await configure();
      submit(); await screen.findByText('需求对照');viewTab('研发与测试');
      expect(screen.getByRole('region',{name:'可判定用例'})).toHaveTextContent('暂无可判定用例');
      expect(screen.getByRole('region',{name:'检查建议'})).toHaveTextContent('缺少');
      expect(screen.getByRole('region',{name:'规则缺口'})).toBeVisible();
      fireEvent.click(screen.getAllByRole('button',{name:'复制草稿'})[0]);
      expect(await screen.findByRole('alert')).toHaveTextContent('未能复制');
    } finally {
      if(old) Object.defineProperty(navigator,'clipboard',old);
      else Reflect.deleteProperty(navigator,'clipboard');
    }
  });
  it('选定资料后才读取正文，追踪旧决定并定位到原句', async () => {
    const { api, props } = await configure();
    expect(api.getMeetingUtterances).not.toHaveBeenCalled();
    expect(api.getDocumentDetail).not.toHaveBeenCalled();
    submit();
    await screen.findByText('需求对照');
    expect(screen.getByText('退款期限为7天。')).toBeVisible();
    viewTab('决策追踪');
    const timeline = screen.getByRole('region', { name: '决策时间线' });
    expect(within(timeline).getByText('已被替代')).toBeVisible();
    fireEvent.click(within(timeline).getAllByRole('button', { name: /评审1/ })[0]);
    await screen.findByText('已决定，退款期限为7天。');
    viewTab('离开草稿并定位转写');
    expect(props.onJump).toHaveBeenCalledWith('then', 'u0', expect.objectContaining({ title: '评审1' }));
  });

  it('再次读取文档前后均校验原出处，换版后清除草稿', async () => {
    const { document } = await configure();
    submit();
    await screen.findByText('需求对照');
    document.document.version = 'V2';
    fireEvent.click(screen.getAllByRole('button', { name: /退款.md/ })[0]);
    expect(await screen.findByRole('alert')).toHaveTextContent('已清除草稿');
    expect(screen.queryByText('退款期限为7天。')).not.toBeInTheDocument();
  });

  it.each(['同 ID 改写原文', '取消文档授权', '同 ID 改写转写'])('分析中%s时阻止显示旧结论', async mode => {
    const data = await configure();
    vi.stubGlobal('Worker', class extends ScriptWorker {
      postMessage(snapshot: ReviewSnapshot) {
        if (mode === '取消文档授权') data.api.listKbDocuments.mockResolvedValue([]);
        if (mode === '同 ID 改写原文') data.document.chunks[0].content = '退款期限改为1天。';
        if (mode === '同 ID 改写转写') data.texts.now[0] = '撤回退款期限调整。';
        super.postMessage(snapshot);
      }
    });
    submit();
    expect(await screen.findByRole('alert')).toHaveTextContent(/失效|变更/);
    expect(screen.queryByText('需求对照')).not.toBeInTheDocument();
  });

  it('打开未变化的出处时，其他资料变化同样使整份分析过期', async () => {
    const { texts } = await configure();
    submit();
    await screen.findByText('需求对照');
    texts.then[0] = '撤回退款期限决定。';
    fireEvent.click(screen.getAllByRole('button', { name: /退款.md/ })[0]);
    expect(await screen.findByRole('alert')).toHaveTextContent('已清除草稿');
    expect(screen.queryByText('核对原始出处')).not.toBeInTheDocument();
  });

  it('复制前原话已失效时不写入剪贴板', async () => {
    const { texts } = await configure();
    const writeText = vi.fn();
    const original = Object.getOwnPropertyDescriptor(navigator, 'clipboard');
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
    try {
      submit();
      await screen.findByText('需求对照');
      viewTab('研发与测试');
      texts.now[0] = '撤回退款期限调整。';
      fireEvent.click(screen.getAllByRole('button', { name: '复制草稿' })[0]);
      expect(await screen.findByRole('alert')).toHaveTextContent('已清除草稿');
      expect(writeText).not.toHaveBeenCalled();
    } finally {
      if (original) Object.defineProperty(navigator, 'clipboard', original);
      else Reflect.deleteProperty(navigator, 'clipboard');
    }
  });

  it('会前提纲含原话，显式复制时含三个步骤和证据标签', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    const original = Object.getOwnPropertyDescriptor(navigator, 'clipboard');
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
    try {
      await configure();
      submit();
      await screen.findByText('需求对照');
      viewTab('会前准备');
      expect(within(screen.getByRole('region', { name: '会前提纲' })).getByText(/带到会上确认/)).toBeVisible();
      viewTab('研发与测试');
      expect(writeText).not.toHaveBeenCalled();
      fireEvent.click(screen.getAllByRole('button', { name: '复制草稿' })[0]);
      await waitFor(() => expect(writeText).toHaveBeenCalledTimes(1));
      expect(writeText.mock.calls[0][0]).toMatch(/待核对】.*\n前提.*\n操作.*\n预期.*\n出处　评审2/);
      viewTab('清空');
      expect(screen.getByLabelText(/需求关键词/)).toHaveValue('');
      expect(screen.queryByText('会前准备')).not.toBeInTheDocument();
      await screen.findByRole('option', { name: '售后' });
    } finally {
      if (original) Object.defineProperty(navigator, 'clipboard', original);
      else Reflect.deleteProperty(navigator, 'clipboard');
    }
  });

  it('取消读取或刷新会议列表后不恢复旧资料', async () => {
    const { api, props, view, speech } = await configure();
    let finish!: (rows: MeetingUtterance[]) => void;
    api.getMeetingUtterances.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    submit();
    await waitFor(() => expect(api.getMeetingUtterances).toHaveBeenCalledTimes(1));
    const request = api.getMeetingUtterances.mock.calls[0][1]!;
    expect(request.aborted).toBe(false);
    viewTab('取消');
    expect(request.aborted).toBe(true);
    await act(async () => { finish(speech('then')); });
    expect(api.getDocumentDetail).not.toHaveBeenCalled();
    submit();
    await screen.findByText('需求对照');
    view.rerender(<ReviewWorkspace {...props} meetings={[props.meetings[0]]} total={1} />);
    expect(screen.queryByText('需求对照')).not.toBeInTheDocument();
    await screen.findByRole('option', { name: '售后' });
    expect(screen.getByLabelText(/需求关键词/)).toHaveValue('');
  });

  it('关闭页面会取消正在等待的正文读取', async () => {
    const { api, view } = await configure();
    api.getMeetingUtterances.mockImplementationOnce(async (_, request) => new Promise((_, reject) => {
      request!.addEventListener('abort', () => reject(request!.reason), { once: true });
    }));
    submit();
    await waitFor(() => expect(api.getMeetingUtterances).toHaveBeenCalledTimes(1));
    const request = api.getMeetingUtterances.mock.calls[0][1]!;
    view.unmount();
    expect(request.aborted).toBe(true);
    expect(api.getDocumentDetail).not.toHaveBeenCalled();
  });

  it('整体时限覆盖资料下载，超时取消在途请求并阻止旧结果发布', async () => {
    const { api } = await configure();
    api.getDocumentDetail.mockImplementationOnce(async (_, request) => new Promise((_, reject) => {
      request!.addEventListener('abort', () => reject(request!.reason), { once: true });
    }));
    vi.useFakeTimers();
    submit();
    await act(async () => { await vi.advanceTimersByTimeAsync(1); });
    const request = api.getDocumentDetail.mock.calls[0][1]!;
    expect(request.aborted).toBe(false);
    await act(async () => { await vi.advanceTimersByTimeAsync(30000); });
    expect(request.aborted).toBe(true);
    expect(screen.getByRole('alert')).toHaveTextContent(/超时/);
    expect(screen.queryByText('需求对照')).not.toBeInTheDocument();
  });

  it('加载失败只提示安全原因，禁止兜底到其他库或展示异常正文', async () => {
    const { api } = await configure();
    api.getMeetingUtterances.mockRejectedValueOnce(new Error('sensitive body'));
    submit();
    expect(await screen.findByRole('alert')).toHaveTextContent('无法读取');
    expect(screen.queryByText(/sensitive body/)).not.toBeInTheDocument();
    expect(api.getDocumentDetail).not.toHaveBeenCalled();
  });

  it('终止或超时会销毁后台计算', async () => {
    const { scope, api } = fixture();
    const snapshot = await readSnapshot(api, scope, signal());
    const terminate = vi.fn();
    vi.stubGlobal('Worker', class { postMessage() {} terminate = terminate; });
    const controller = new AbortController();
    const job = runAnalysis(snapshot, controller.signal);
    controller.abort();
    await expect(job).rejects.toThrow();
    vi.useFakeTimers();
    const timeout = runAnalysis(snapshot, signal());
    vi.advanceTimersByTime(30000);
    await expect(timeout).rejects.toThrow('分析超时');
    expect(terminate).toHaveBeenCalledTimes(2);
  });
});
