// @vitest-environment jsdom
// Cross-wave regressions with synthetic catalogs, task responses and clipboard only.
import fs from 'node:fs';
import path from 'node:path';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { AuditFlowController } from '../src/agent/AuditFlow';
import { HandoffPreview, computeHandoffCanonicalDigest } from '../src/agent/HandoffPreview';
import { ValidationFlow } from '../src/agent/ValidationFlow';
import { ApiClientError } from '../src/services/apiClient';
import { useConnectionStore } from '../src/stores/connectionStore';
import { buildHandoffDraft, reconcileEditedHandoffDraft, toHandoffCandidates } from '../src/review/agent/handoffDraft';
import { compareThreeWay } from '../src/review/agent/compare';
import { buildCrossMeetingLineage } from '../src/review/agent/lineage';
import { buildBenchmarkTestCases } from '../src/review/agent/testCases';
import { buildStudyQuizCard } from '../src/review/agent/quiz';

const originalBridge = window.copilotBridge;
const originalClient = useConnectionStore.getState().apiClient;
afterEach(() => {
  cleanup();
  window.copilotBridge = originalBridge;
  useConnectionStore.setState({apiClient: originalClient});
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function fixture() {
  const read = (file: string) => fs.readFileSync(path.resolve(__dirname, '../../e2e/fixtures/w29', file), 'utf8');
  const { kb, meeting, documents } = JSON.parse(read('materials.json'));
  const rows = read('transcript.jsonl').trim().split('\n').map(line => JSON.parse(line));
  const meetings = [{ ...meeting, id: meeting.meeting_id }];
  const docs = [documents.v1, documents.v3, documents.v4].map(d => ({
    ...d, id: d.doc_id, filename: d.title, chunk_count: d.chunks.length,
  }));
  const materials = {
    kbId: kb.kb_id, oldDoc: documents.v1, newDoc: documents.v4,
    meetingUtterances: rows, meetingMeta: meetings[0],
  };
  const selection = {
    kb_id: kb.kb_id, old_doc: documents.v1, new_doc: documents.v4, meeting,
  };
  const task_id = 'a'.repeat(32);
  const api = {
    listKnowledgeBases: async () => ({items: [{...kb, id: kb.kb_id, doc_count: docs.length}]}),
    listKbDocuments: async () => docs,
    getDocumentDetail: async (id: string) => docs.find(d => d.id === id),
    listMeetings: async () => ({items: meetings, total: meetings.length}),
    getMeetingUtterances: async () => rows,
    getAgentCapabilities: async () => ({
      version: 'w32.1', prepare: true, watch: true, max_topics: 6,
      audit: true, audit_max_clauses: 120, audit_max_weak_clues: 3,
      lineage: true, coach: true, lineage_max_meetings: 8, lineage_max_slots: 64,
      checks: true, impact: true, validation_max_cases: 64,
      handoff: true, handoff_max_items: 64, handoff_permit_ttl_sec: 10,
    }),
    createAgentTask: async (_sid: string, p: {generation:number, snapshot:string}) => ({task_id, generation:p.generation, snapshot:p.snapshot, state:'RUNNING'}),
    submitAgentCandidates: async (_sid: string, _tid: string, p: {generation:number}) => ({task_id, generation:p.generation, state:'WAITING_INPUT'}),
    getAgentTaskStatus: async (_sid: string, _tid: string, generation:number) => ({
      task_id, generation, state:'WAITING_INPUT', pause_id:'b'.repeat(32), remaining_ms:120000, slots:[1],
    }),
    resumeAuditTask: async () => {throw new ApiClientError('stale snapshot', 409, 'AGENT_STALE')},
    resumeAgentTask: vi.fn(),
    resumeLineageTask: vi.fn(),
    getMeetingSegments: vi.fn(async () => []),
    cancelAgentTask: vi.fn(async () => ({})),
    releaseAgentTask: vi.fn(async () => ({})),
    resumeHandoffTask: async (_sid: string, _tid: string, p: {generation:number, action:string, preview_digest:string}) => {
      const result = { task_id, generation:p.generation, action:p.action, pending_slots:[] };
      if (p.action !== 'issue_copy_permit') return {...result, state:'CANCELLED'};
      return {...result, state:'DONE', copy_permit:{
        receipt_id:'c'.repeat(32), expires_in_sec:10, preview_digest:p.preview_digest,
      }};
    },
  };
  return {api: api as any, selection, materials, meetings, docs};
}

async function openWorkspace({api, meetings}: ReturnType<typeof fixture>) {
  for (const flag of ['W28_AGENT','W29_AUDIT','W30_LINEAGE','W31_VALIDATION','W32_HANDOFF']) {
    vi.stubGlobal('__' + flag + '_BUILD__', true);
  }
  const {default: ReviewWorkspace} = await import('../src/review/ReviewWorkspace');
  render(<ReviewWorkspace api={api} meetings={meetings} total={1} selectedId={null} onJump={vi.fn()} />);
  fireEvent.click(await screen.findByRole('button', {name:'本场关注准备'}));
  await screen.findByTestId('agent-tab-prepare');
}

it('R02 Real parent loads only metadata before selection and wires all four flows', async () => {
  const data = fixture();
  const { api, meetings, docs, selection } = data;
  const readDocs = vi.spyOn(api, 'getDocumentDetail');
  const readMeeting = vi.spyOn(api, 'getMeetingUtterances');
  const listDocs = vi.spyOn(api, 'listKbDocuments');
  const create = vi.spyOn(api, 'createAgentTask');
  await openWorkspace(data);
  fireEvent.click(screen.getByTestId('agent-tab-audit'));
  const picker = screen.getByRole('region',{name:'三方核查材料选择'});
  const options = (within(picker).getByLabelText('知识库') as HTMLSelectElement).options;
  await waitFor(() => expect(options.length).toBeGreaterThan(1), {
    onTimeout: () => new Error('知识库下拉框只有占位项，未加载合成知识库'),
  });
  expect(listDocs).not.toHaveBeenCalled();
  const choose = (scope: HTMLElement, label: string, value: string) =>
    fireEvent.change(within(scope).getByLabelText(label), {target: {value}});
  choose(picker, '知识库', selection.kb_id);
  await waitFor(() => expect(within(picker).getAllByRole('option').length).toBeGreaterThan(7));
  expect(listDocs).toHaveBeenCalledTimes(1);

  fireEvent.click(screen.getByTestId('agent-tab-checks'));
  fireEvent.click(screen.getByTestId('w31-flow-tab-materials'));
  const validation = screen.getByTestId('w31-materials-stage');
  await within(validation).findByRole('option', {name: /Wave29/});
  choose(validation, '知识库', selection.kb_id);
  await waitFor(() => expect(within(validation).getAllByRole('option').length).toBeGreaterThan(7));

  fireEvent.click(screen.getByTestId('agent-tab-handoff'));
  const handoff = await screen.findByTestId('handoff-scope-picker');
  choose(handoff, '知识库', selection.kb_id);
  await waitFor(() => expect(within(handoff).getAllByRole('option').length).toBeGreaterThan(7));
  choose(handoff, '旧稿文档', docs[0].id);
  choose(handoff, '新稿文档', docs[2].id);
  choose(handoff, '已结束真实会议', meetings[0].id);
  expect(readDocs).not.toHaveBeenCalled();
  expect(readMeeting).not.toHaveBeenCalled();
  fireEvent.click(within(handoff).getByText('加载三方选区并生成草稿'));
  await waitFor(() => expect((screen.getByTestId('handoff-draft-editor') as HTMLTextAreaElement).value).toContain('【已明确规则】'));
  expect(readDocs).toHaveBeenCalledTimes(2);
  expect(readMeeting).toHaveBeenCalledTimes(1);
  await preview();
  expect(create.mock.calls[0]?.[1]).toMatchObject({kind: 'handoff'});
  choose(handoff, '新稿文档', docs[1].id);
  expect(screen.queryByTestId('handoff-verbatim-preview')).toBeNull();
  expect(screen.queryByTestId('handoff-confirm-copy-btn')).toBeNull();

  fireEvent.click(screen.getByTestId('agent-tab-history-line'));
  const lineage = screen.getByTestId('w30-workspace-history-line');
  await within(lineage).findByRole('option', {name:/秒杀订单/});
  choose(lineage, '主会', meetings[0].id);
  expect(readMeeting).toHaveBeenCalledTimes(1);
  fireEvent.click(within(lineage).getByText('加载跨会脉络'));
  await waitFor(() => expect(create.mock.calls[1]?.[1]).toMatchObject({kind: 'lineage'}));
  expect(readMeeting).toHaveBeenCalledTimes(2);
});

it('R03 Contradictory meeting and document thresholds cannot be verified', () => {
  const { materials: m } = fixture();
  m.newDoc.chunks[0].content = m.newDoc.chunks[0].content.replace('15 分钟','45 分钟');
  const item = compareThreeWay(m).items.find(i => i.id === 'item-timeout-scope')!;
  expect(item.verdict).toBe('conflict');
});

it('R04a Stale response on resume clears dependent UI state', async () => {
  const {api, selection} = fixture();
  const flow = new AuditFlowController(() => {});
  await flow.startAudit(api, selection);
  expect(flow.getState().status).toBe('waiting_input');
  flow.updateLocalSuggestion(flow.getState().items[0]!.id, '临时建议');
  await flow.resumeAudit(api, 'keep_pending');
  const state = flow.getState();
  expect(state.status).toBe('stale');
  expect([state.snapshot === null, state.items.length, Object.keys(state.localSuggestions).length]).toEqual([true, 0, 0]);
});

it('R04 A terminal STALE status also clears evidence when HTTP succeeded', async () => {
  const {api, selection} = fixture();
  api.getAgentTaskStatus = async () => ({state:'STALE'});
  const flow = new AuditFlowController(() => {});
  await flow.startAudit(api, selection);
  expect(flow.getState()).toMatchObject({
    status:'stale', snapshot:null, compareResult:null, items:[], selectedItemId:null, activeTask:null,
  });
});

it('R04b A new version under the same doc ID invalidates evidence', async () => {
  const {api, selection, docs} = fixture();
  const flow = new AuditFlowController(() => {});
  await flow.startAudit(api, selection);
  expect(flow.getState().status).toBe('waiting_input');
  docs[2].version = 'v5';
  await flow.openEvidenceWithReverify(api, flow.getState().items[0]!.id);
  expect(flow.getState().evidenceStatus).not.toBe('verified');
});

function sample(day: number, text: string) {
  const id = 'm-' + day;
  const u = {utterance_id:'u-'+day, meeting_id:id, speaker_id:'spk-1', speaker_name:'产品负责人',
    speaker_color:'#2563eb', channel:'loopback', text, start_ms:1000, end_ms:3000};
  const date = '2026-12-' + day;
  const meeting = {id, title:'合成会议'+day, started_at:date+'T10:00:00Z', ended_at:date+'T10:30:00Z',
    status:'ended', source_mode:'live', duration_s:1800, speaker_count:1, segment_count:1,
    utterance_count:1, has_summary:false, offset:0};
  return {meeting, utterances:[u], utf16:text.length} as any;
}

it.each(['撤回普通订单付款时限15分钟。','普通订单付款时限从15分钟改为10分钟。'])('R05 Missing predecessor %s', text => {
  const m1 = sample(28,'决定普通订单付款时限为30分钟。');
  const m2 = sample(29,text);
  const r = buildCrossMeetingLineage({selectedMeetings:[m1,m2],currentMeetingId:'m-29',topic:''});
  expect(r.entries.some(i => !!i.caution)).toBe(true);
});

it.each(['决定支付回调重试次数为3次。','决定库存锁定时长为15分钟。'])('R06 No evidence for the answer %s', text => {
  const m = sample(28,text);
  const result = buildCrossMeetingLineage({selectedMeetings:[m],currentMeetingId:'m-28',topic:''});
  const u = m.utterances[0];
  const card = buildStudyQuizCard({
    studyUtterance:{
      key:'m-28\0seg\0u-28', meetingId:'m-28', meetingTitle:m.meeting.title,
      meetingStartedAt:m.meeting.started_at, segmentId:'seg', utteranceId:u.utterance_id,
      row:0, speakerId:u.speaker_id, speakerName:u.speaker_name,
      startMs:u.start_ms, endMs:u.end_ms, text, isMergedSegment:false,
    }, lineageResult:result,
  });
  expect(card.scorable).toBe(false);
});

it('R07 The rule summary tracks the selected 20 minute threshold', () => {
  const {materials} = fixture();
  const c = materials.newDoc.chunks[0];
  c.content = c.content.replace('15 分钟','20 分钟');
  materials.meetingUtterances[2].text = materials.meetingUtterances[2].text.replace('15 分钟','20 分钟');
  render(<ValidationFlow initialMaterials={materials} initialDraftVersion="v4" />);
  fireEvent.click(screen.getByTestId('w31-flow-tab-impact'));
  const panel = screen.getByTestId('w31-impact-col-rule-basis');
  expect(panel.querySelector('p')?.textContent).toContain('满 20 分钟');
  expect(panel.querySelector('p')?.textContent).not.toContain('满 15 分钟');
  const input = {...materials, draftVersion:'v4' as const};
  const boundary = buildBenchmarkTestCases(input).cases.find(c => c.category === 'boundary');
  expect(boundary?.trialContext.elapsedMinutes).toBe(20);
  expect(boundary?.expectedOutcome).toBe('close_order');
  expect(buildHandoffDraft(input).sections.acceptance.join('\n')).not.toContain('经过 15 分钟');
});

async function withLocalMaterial() {
  const {materials} = fixture();
  const meta = {displayName:'orderClose.ts', ext:'.ts', lineCount:24, sizeBytes:512};
  const materialRef = 'ref_order_close_ts_01';
  const snippet = 'export const SECKILL_ORDER_TIMEOUT_MINUTES = 15;';
  const revoke = vi.fn(async () => ({ok:true}));
  let revoked = false;
  const bridge = {
    pick: async () => ({ok:true, pickToken:'t1', expiresInMs:60000, files:[{...meta,previewId:'prev'}], rejected:[]}),
    authorize: async ({scopeSnapshot}: {scopeSnapshot:string}) => ({ok:true, grantId:'g1', scopeSnapshot,
      files:[{...meta,materialRef,contentSha256:'e'.repeat(64)}], rejected:[]}),
    match: async () => revoked ? {ok:false,code:'revoked'} : {ok:true,grantId:'g1',files:[{
      materialRef, displayName:meta.displayName,
      matches:[{category:'timeout_constant',lineNumber:14,startLine:14,endLine:14,snippet,inCommentOrString:false}],
    }]},
    revoke,
  };
  window.copilotBridge = {agentMaterial: bridge} as any;
  render(<ValidationFlow initialMaterials={materials} initialDraftVersion="v4"
    agentBuildEnabled auditBuildEnabled lineageBuildEnabled validationBuildEnabled localFilesBuildEnabled />);
  fireEvent.click(screen.getByTestId('w31-flow-tab-materials'));
  fireEvent.click(screen.getByTestId('w31-material-pick-btn'));
  fireEvent.click(await screen.findByTestId('w31-material-authorize-btn'));
  const panel = await screen.findByTestId('w31-impact-panel');
  expect(panel.textContent).toContain('SECKILL_ORDER_TIMEOUT_MINUTES');
  return {revoke, revokeOnHost: () => {revoked = true}, root:screen.getByTestId('w31-validation-flow')};
}

it('R08 The renderer drops cached code when the window is hidden and the host revokes', async () => {
  const {root, revokeOnHost} = await withLocalMaterial();
  revokeOnHost();
  const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
  const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(true);
  fireEvent(window, new Event('blur'));
  fireEvent(document, new Event('visibilitychange'));
  visibility.mockReturnValue('visible');
  hidden.mockReturnValue(false);
  fireEvent(document, new Event('visibilitychange'));
  fireEvent(window, new Event('focus'));
  await act(async () => {});
  expect(root.textContent?.includes('SECKILL_ORDER_TIMEOUT_MINUTES')).toBe(false);
});

it('R09 The counterexample and validation flow share a single version', async () => {
  const {root, revoke} = await withLocalMaterial();
  fireEvent.click(screen.getByTestId('w31-flow-tab-counter'));
  fireEvent.click(screen.getByTestId('ce-draft-v3'));
  const v3 = screen.getByTestId('ce-draft-v3').getAttribute('aria-pressed') === 'true';
  fireEvent.click(screen.getByTestId('w31-flow-tab-impact'));
  expect(v3).toBe(true);
  expect(root.dataset.draftVersion).toBe('v3');
  expect(revoke).toHaveBeenCalled();
  expect(root.textContent?.includes('SECKILL_ORDER_TIMEOUT_MINUTES')).toBe(false);
});

async function preview() {
  fireEvent.click(screen.getByTestId('handoff-preview-btn'));
  const pre = await screen.findByTestId('handoff-verbatim-preview');
  fireEvent.click(screen.getByTestId('handoff-risk-checkbox'));
  return pre.textContent;
}

it('R10 Issue in progress, unmount, delayed success', async () => {
  const {api, materials} = fixture();
  const writes:string[] = [];
  const orig = api.resumeHandoffTask;
  const actions:string[] = [];
  let release!:()=>void;
  const late = new Promise<void>(resolve => {release = resolve});
  api.resumeHandoffTask = async (...args:[string, string, {action:string}]) => {
    actions.push(args[2].action);
    const reply = await orig(...args);
    if (args[2].action === 'issue_copy_permit') await late;
    return reply;
  };
  const {unmount} = render(<HandoffPreview api={api} initialMaterials={materials}
    clipboardWriter={{writeText:async t => void writes.push(t)}} />);
  await preview();
  fireEvent.click(screen.getByTestId('handoff-confirm-copy-btn'));
  expect(actions).toEqual(['issue_copy_permit']);
  unmount();
  await act(async () => {release(); await late});
  expect(actions).toContain('cancel');
  expect(writes.length).toBe(0);
});

it('R11 Unverified addition should not be in confirmed rules in the actual copy', async () => {
  const {api, materials} = fixture();
  const writes:string[] = [];
  render(<HandoffPreview api={api} initialMaterials={materials}
    clipboardWriter={{writeText:async t => void writes.push(t)}} />);
  const editor = screen.getByTestId('handoff-draft-editor') as HTMLTextAreaElement;
  const edit = '所有订单付款时限统一为99分钟。';
  fireEvent.change(editor, {target:{value:editor.value.replace('【已明确规则】','【已明确规则】\n- '+edit)}});
  expect(screen.getByTestId('handoff-unverified-edits-notice').textContent).toContain('99');
  const frozen = await preview();
  await act(async () => {fireEvent.click(screen.getByTestId('handoff-confirm-copy-btn'))});
  expect(writes[0]).toBe(frozen);
  const rules = writes[0]?.split('【已明确规则】')[1]?.split('【验收标准】')[0];
  expect(rules).not.toContain(edit);
  expect(writes[0]?.split('【待确认事项】')[1]).toContain('本人补充（待确认）：' + edit);
});

it('R10 Time awaiting a response counts against the local copy deadline', async () => {
  const { api, materials } = fixture();
  const writeText = vi.fn(async () => {});
  const resume = api.resumeHandoffTask;
  let now = 0;
  api.resumeHandoffTask = async (...args: unknown[]) => {
    now += 10_000;
    return resume(...args);
  };
  render(<HandoffPreview api={api} initialMaterials={materials} clock={() => now} clipboardWriter={{writeText}} />);
  await preview();
  fireEvent.click(screen.getByTestId('handoff-confirm-copy-btn'));
  expect((await screen.findByTestId('handoff-error-banner')).textContent).toContain('10 秒');
  expect(writeText).not.toHaveBeenCalled();
});

it('R11 Unverified acceptance moves to pending without removing spaces or blank lines', async () => {
  const { api, materials } = fixture();
  const writeText = vi.fn(async (_text: string) => {});
  render(<HandoffPreview api={api} initialMaterials={materials} clipboardWriter={{writeText}} />);
  const editor = screen.getByTestId('handoff-draft-editor') as HTMLTextAreaElement;
  const edit = '关闭所有订单。';
  const value = editor.value.replace('【验收标准】', '  【验收标准】  \n\n\n  - ' + edit + '  ');
  fireEvent.change(editor, {target:{value}});
  const frozen = await preview();
  expect(frozen).toContain('  【验收标准】  \n\n\n');
  expect(frozen?.split('【待确认事项】')[0]).not.toContain(edit);
  expect(frozen?.split('【待确认事项】')[1]).toContain('  - 本人补充（待确认）：' + edit + '  ');
  fireEvent.click(screen.getByTestId('handoff-confirm-copy-btn'));
  await waitFor(() => expect(writeText).toHaveBeenCalledWith(frozen));
});

it('R11 Removing a negation never counts as a verbatim match', () => {
  const {materials} = fixture();
  const draft = buildHandoffDraft({...materials, draftVersion:'v4'});
  expect(draft.plainText).toContain('不适用秒杀规则');
  const edited = draft.plainText.replace('不适用秒杀规则', '适用秒杀规则');
  const result = reconcileEditedHandoffDraft(draft, edited);
  expect(result.hasUnverifiedEdits).toBe(true);
  expect(result.reviewedPlainText.split('【待确认事项】')[1]).toContain('适用秒杀规则');
  expect(result.reviewedPlainText.split('【待确认事项】')[0]).not.toContain('适用秒杀规则');
});

it('R11 Reviewing a non-matching document version repeatedly does not invent edits to the goal', () => {
  const {materials} = fixture();
  const draft = buildHandoffDraft({...materials, newDoc:{...materials.newDoc, version:'V2.1'}, draftVersion:'v4'});
  const original = reconcileEditedHandoffDraft(draft, draft.plainText);
  expect(toHandoffCandidates(original.reconciledDraft).some(i => i.user_edited)).toBe(false);
  const first = reconcileEditedHandoffDraft(draft, draft.plainText + '\n- 正式上线前复核');
  const again = reconcileEditedHandoffDraft(draft, first.reviewedPlainText);
  expect(again.reviewedPlainText).toBe(first.reviewedPlainText);
  expect(again.reviewedPlainText).not.toContain('目标描述已修改');
  expect(again.reviewedPlainText).toContain('本人补充（待确认）：正式上线前复核');
});

it('R11 More than 64 items cannot silently yield a partial set of candidates', async () => {
  const { api, materials } = fixture();
  const create = vi.spyOn(api, 'createAgentTask');
  render(<HandoffPreview api={api} initialMaterials={materials} />);
  const editor = screen.getByTestId('handoff-draft-editor') as HTMLTextAreaElement;
  const value = editor.value + '\n- 正式上线前复核'.repeat(64);
  fireEvent.change(editor, {target:{value}});
  fireEvent.click(screen.getByTestId('handoff-preview-btn'));
  expect((await screen.findByTestId('handoff-error-banner')).textContent).toContain('64 条');
  expect(create).not.toHaveBeenCalled();
  expect(editor.value).toBe(value);
});

it('R12 A 200-sentence scope is within the snapshot budget', async () => {
  const {selection:s, materials:m} = fixture();
  const params = {
    ...s, meeting:{...s.meeting, utterance_count:200}, draft_version:'v4' as const,
    utterances:Array.from({length:200}, (_, i) => ({
      ...m.meetingUtterances[0], utterance_id:'utt_'+i, start_ms:i*1000, end_ms:i*1000+500, text:'好。',
    })),
  };
  expect((await computeHandoffCanonicalDigest({...params, utterances:params.utterances.slice(0,5)})).snapshot).toHaveLength(64);
  await expect(computeHandoffCanonicalDigest({...params, utterances: Array(6001).fill(params.utterances[0])}))
    .rejects.toMatchObject({code:'TOO_LARGE'});
  const result = await computeHandoffCanonicalDigest(params);
  expect(result.transcriptUtf16).toBe(400);
});

it('R13 A delayed idempotent create does not erase a live pause', async () => {
  const {LocalCoreApiClient} = await import('../src/services/apiClient');
  const session = 'a'.repeat(32), task_id = 'b'.repeat(32), pause_id = 'd'.repeat(32);
  const snapshot = '9'.repeat(64), generation = 1;
  const create = {request_id:'c'.repeat(32), kind:'prepare' as const, generation,
    scope:{meeting_id:'mtg_1', offset:0}, snapshot};
  const json = (body:object, status=200) => new Response(JSON.stringify(body),
    {status,headers:{'Content-Type':'application/json','Cache-Control':'no-store'}});
  const created = () => json({task_id, generation, state:'RUNNING', snapshot}, 201);
  let release!:()=>void;
  const late = new Promise<void>(resolve => {release = resolve});
  const replies = [
    () => late.then(created), created,
    () => json({task_id,generation,state:'WAITING_INPUT'}),
    () => json({task_id,generation,state:'WAITING_INPUT',pause_id,remaining_ms:10000,slots:[1]}),
    () => json({task_id,generation,state:'DONE',selected_slots:[1]}),
  ];
  const client = new LocalCoreApiClient({
    baseUrl:'http://127.0.0.1:19999', token:'synthetic',
    fetchFn:async () => replies.shift()!(),
  });
  const first = client.createAgentTask(session, create);
  await client.createAgentTask(session, create);
  await client.submitAgentCandidates(session, task_id, {
    generation,snapshot,items:[{slot:1,category:'pending',refs:[{row:0,utterance_id:'utt_01'}]}],
  });
  const waiting = await client.getAgentTaskStatus(session, task_id, generation);
  expect(waiting.state).toBe('WAITING_INPUT');
  release();
  await first;
  const result = await client.resumeAgentTask(session, task_id, {generation,snapshot,pause_id,selected_slots:[1]});
  expect(result.state).toBe('DONE');
});

it('Control: unchanged W29 example keeps its verified threshold', () => {
  const {materials} = fixture();
  const item = compareThreeWay(materials).items.find(i => i.id === 'item-timeout-scope')!;
  expect(item.verdict).toBe('verified');
});

it('Control: valid W32 handshake and no invalidation writes exactly the preview once', async () => {
  const {api, materials} = fixture();
  const writes:string[] = [];
  render(<HandoffPreview api={api} initialMaterials={materials}
    clipboardWriter={{writeText:async t => void writes.push(t)}} />);
  const frozen = await preview();
  await act(async () => {fireEvent.click(screen.getByTestId('handoff-confirm-copy-btn'))});
  expect(writes).toEqual([frozen]);
});
