/**
 * Wave 29 Batch III tests for `M29-FE-003` (W29-06-01 .. W29-06-04 + dual-gate Workspace mount).
 */

import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, act } from '@testing-library/react';
import { AuditView } from '../src/agent/AuditView';
import { EvidenceDialog } from '../src/agent/EvidenceDialog';
import { getRegisteredAgentViews } from '../src/agent/registry';
import { AgentPrepareWorkspace } from '../src/agent/Workspace';
import { ApiClientError, LocalCoreApiClient } from '../src/services/apiClient';
import { AuditSnapshotError } from '../src/agent/snapshot';
import type { AuditFlowApi, AuditFlowController } from '../src/agent/AuditFlow';

const FIXTURE_DIR = path.resolve(__dirname, '../../e2e/fixtures/w29');

function loadW29Fixture() {
  const mat = JSON.parse(fs.readFileSync(path.join(FIXTURE_DIR, 'materials.json'), 'utf-8'));
  const rows = fs
    .readFileSync(path.join(FIXTURE_DIR, 'transcript.jsonl'), 'utf-8')
    .split('\n')
    .filter((ln) => ln.trim())
    .map((ln) => JSON.parse(ln));
  return { mat, rows };
}

function makeFixturesForUi(opts?: { mutateV3Content?: boolean }) {
  const { mat, rows } = loadW29Fixture();
  const docMap = new Map<string, any>();
  for (const key of ['v1', 'v3', 'v4']) {
    const d = structuredClone(mat.documents[key]);
    if (key === 'v3' && opts?.mutateV3Content) {
      d.chunks[0].content += '（已被篡改）';
    }
    docMap.set(d.doc_id, d);
  }

  const kbs = [{ id: mat.kb.kb_id, name: mat.kb.name, enabled: true, is_mock: false, doc_count: 3 }];
  const docs = Array.from(docMap.values()).map((d) => ({
    id: d.doc_id,
    kb_id: d.kb_id,
    filename: d.title,
    version: d.version,
    enabled: true,
    status: 'ready',
    is_mock: false,
    chunk_count: d.chunks.length,
  }));
  const meetings = [
    {
      id: mat.meeting.meeting_id,
      title: mat.meeting.title,
      status: 'ended',
      source_mode: 'live',
      is_mock: false,
      started_at: mat.meeting.started_at,
      ended_at: mat.meeting.ended_at,
      utterance_count: rows.length,
      offset: 0,
    },
  ];

  const api: AuditFlowApi = {
    listKnowledgeBases: vi.fn(async () => ({ items: kbs })) as any,
    listKbDocuments: vi.fn(async () => docs) as any,
    listMeetings: vi.fn(async () => ({ items: meetings, total: 1 })) as any,
    getDocumentDetail: vi.fn(async (docId: string) => {
      const d = docMap.get(docId);
      return { id: d.doc_id, kb_id: d.kb_id, chunks: d.chunks };
    }) as any,
    getMeetingUtterances: vi.fn(async () => rows) as any,
  };

  return { mat, rows, kbs, docs, meetings, api, docMap };
}

describe('M29-FE-003 three-column audit UI, evidence dialog & dual gate', () => {
  it('W29-06-01 switches v3 -> v4, clears old draft/gaps, and keeps stock & unknown pending', async () => {
    const fx = makeFixturesForUi();
    render(
      <AuditView
        api={fx.api}
        knowledgeBases={fx.kbs as any}
        documents={fx.docs as any}
        meetings={fx.meetings as any}
        initialSelection={{
          kbId: fx.mat.kb.kb_id,
          oldDocId: 'doc_w29_v1',
          meetingId: fx.mat.meeting.meeting_id,
          meetingOffset: 0,
          newDocId: 'doc_w29_v3',
        }}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
    await waitFor(() => expect(screen.getByText(/missing_scope_subject/)).toBeInTheDocument());
    expect(screen.getByText(/missing_payment_check_step/)).toBeInTheDocument();

    // Edit local suggestion on v3
    const textarea = screen.getByLabelText('修改建议：超时关单适用范围与时限') as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: 'v3 临时建议' } });
    expect(textarea.value).toBe('v3 临时建议');

    // Switch to v4 -> atomic clear
    fireEvent.change(screen.getByLabelText('会后新稿'), { target: { value: 'doc_w29_v4' } });
    expect(screen.queryByText(/missing_scope_subject/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
    await waitFor(() => expect(screen.getByLabelText('三栏对照视图')).toBeInTheDocument());
    expect(screen.queryByText(/missing_scope_subject/)).not.toBeInTheDocument();
    expect(screen.queryByText(/missing_payment_check_step/)).not.toBeInTheDocument();
    expect(screen.getByText(/missing_stock_transition/)).toBeInTheDocument();
    expect(screen.getByText(/missing_retry_rule/)).toBeInTheDocument();
    // Old v3 suggestion must be wiped
    const v4Textarea = screen.getByLabelText('修改建议：超时关单适用范围与时限') as HTMLTextAreaElement;
    expect(v4Textarea.value).toBe('');
  });

  it('W29-06-02 highlights all 3 columns, filters by status, and supports dark mode', async () => {
    const fx = makeFixturesForUi();
    render(
      <AuditView
        api={fx.api}
        knowledgeBases={fx.kbs as any}
        documents={fx.docs as any}
        meetings={fx.meetings as any}
        darkMode
        initialSelection={{
          kbId: fx.mat.kb.kb_id,
          oldDocId: 'doc_w29_v1',
          meetingId: fx.mat.meeting.meeting_id,
          meetingOffset: 0,
          newDocId: 'doc_w29_v3',
        }}
      />,
    );

    expect(screen.getByTestId('w29-audit-view').className).toContain('dark');
    fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
    await waitFor(() => expect(screen.getByLabelText('三栏对照视图')).toBeInTheDocument());

    const oldCol = screen.getByLabelText('旧稿章节');
    const mtgCol = screen.getByLabelText('会议原话上下文');
    const newCol = screen.getByLabelText('新稿章节');
    expect(oldCol.querySelector('[data-highlighted="true"]')).not.toBeNull();
    expect(mtgCol.querySelector('[data-highlighted="true"]')).not.toBeNull();
    expect(newCol.querySelector('[data-highlighted="true"]')).not.toBeNull();

    fireEvent.click(screen.getByRole('tab', { name: '遗漏' }));
    expect(screen.getByText('关单前先查支付结果')).toBeInTheDocument();
    expect(screen.queryByText('已付款订单优先保护')).not.toBeInTheDocument();
  });

  it('W29-06-03 hides raw utterance quotes completely when EvidenceDialog is stale or failed', () => {
    const secretQuote = '只在这次秒杀活动里试。到期还没付的，关单后马上把库存放回去。';
    const { rerender } = render(
      <EvidenceDialog
        status="verified"
        title="超时关单适用范围与时限"
        oldRefs={[{ role: 'old_doc', id: 'c1', headingPath: '1', quote: '旧稿 30 分钟' }]}
        meetingRefs={[{ role: 'meeting', id: 'u4', row: 3, timeLabel: '25:14', quote: secretQuote }]}
        newRefs={[{ role: 'new_doc', id: 'c3', headingPath: '1', quote: '新稿 15 分钟' }]}
        onClose={vi.fn()}
      />,
    );
    expect(screen.getByText(secretQuote)).toBeInTheDocument();

    rerender(
      <EvidenceDialog
        status="stale"
        title="超时关单适用范围与时限"
        oldRefs={[{ role: 'old_doc', id: 'c1', headingPath: '1', quote: '旧稿 30 分钟' }]}
        meetingRefs={[{ role: 'meeting', id: 'u4', row: 3, timeLabel: '25:14', quote: secretQuote }]}
        newRefs={[{ role: 'new_doc', id: 'c3', headingPath: '1', quote: '新稿 15 分钟' }]}
        onClose={vi.fn()}
      />,
    );
    expect(screen.queryByText(secretQuote)).not.toBeInTheDocument();
    expect(screen.queryByText('旧稿 30 分钟')).not.toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('原文复读失败或任务已失效');
  });

  it('W29-06-04 keeps suggestion edits ephemeral with ZERO storage writes or PRD mutation', async () => {
    const fx = makeFixturesForUi();
    const originalV3Text = fx.docMap.get('doc_w29_v3').chunks[0].content;
    const localSetSpy = vi.spyOn(Storage.prototype, 'setItem');
    const ctrlRef: { current: AuditFlowController | null } = { current: null };

    render(
      <AuditView
        api={fx.api}
        knowledgeBases={fx.kbs as any}
        documents={fx.docs as any}
        meetings={fx.meetings as any}
        controllerRef={ctrlRef}
        initialSelection={{
          kbId: fx.mat.kb.kb_id,
          oldDocId: 'doc_w29_v1',
          meetingId: fx.mat.meeting.meeting_id,
          meetingOffset: 0,
          newDocId: 'doc_w29_v3',
        }}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
    await waitFor(() => expect(screen.getByLabelText('修改建议：超时关单适用范围与时限')).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText('修改建议：超时关单适用范围与时限'), {
      target: { value: '建议补充仅限本次秒杀' },
    });

    expect(fx.docMap.get('doc_w29_v3').chunks[0].content).toBe(originalV3Text);
    expect(ctrlRef.current?.getState().items.find((i) => i.topicKey === 'timeout_scope')?.verdict).toBe('insufficient');
    expect(localSetSpy).not.toHaveBeenCalled();
    localSetSpy.mockRestore();
  });

  it('dual-gate hides audit tab for w28.1 / build-disabled and mounts AuditView for w29.1', () => {
    const w28Cap = { version: 'w28.1' as const, prepare: true as const, watch: true as const, max_topics: 6 as const };
    const w29Cap = {
      ...w28Cap,
      version: 'w29.1' as const,
      audit: true as const,
      audit_max_clauses: 120 as const,
      audit_max_weak_clues: 3 as const,
    };
    expect(getRegisteredAgentViews(w28Cap, { agentBuildEnabled: true, auditBuildEnabled: true })).toEqual(['prepare']);
    expect(getRegisteredAgentViews(w29Cap, { agentBuildEnabled: true, auditBuildEnabled: false })).toEqual(['prepare']);
    expect(getRegisteredAgentViews(w29Cap, { agentBuildEnabled: false, auditBuildEnabled: true })).toEqual([]);
    expect(getRegisteredAgentViews(w29Cap, { agentBuildEnabled: true, auditBuildEnabled: true })).toEqual(['prepare', 'audit']);

    const fx = makeFixturesForUi();
    const { rerender } = render(
      <AgentPrepareWorkspace
        capabilities={w28Cap}
        onClose={vi.fn()}
        agentBuildEnabled
        auditBuildEnabled={false}
      />,
    );
    expect(screen.queryByRole('tab', { name: '三方核查' })).not.toBeInTheDocument();

    // agentBuildEnabled=false + auditBuildEnabled=true MUST still hide tab
    rerender(
      <AgentPrepareWorkspace
        capabilities={w29Cap}
        onClose={vi.fn()}
        agentBuildEnabled={false}
        auditBuildEnabled
      />,
    );
    expect(screen.queryByRole('tab', { name: '三方核查' })).not.toBeInTheDocument();

    rerender(
      <AgentPrepareWorkspace
        capabilities={w29Cap}
        onClose={vi.fn()}
        agentBuildEnabled
        auditBuildEnabled
        auditProps={{
          api: fx.api,
          knowledgeBases: fx.kbs as any,
          documents: fx.docs as any,
          meetings: fx.meetings as any,
        }}
      />,
    );
    fireEvent.click(screen.getByRole('tab', { name: '三方核查' }));
    expect(screen.getByTestId('w29-audit-view')).toBeInTheDocument();
  });

  it('exercises full mock AuditApiTransport: WAITING_INPUT actions, v3->v4 cancel/release, 409 STALE clear & evidence reverify tamper hide', async () => {
    const taskId = 't1111111111111111111111111111111';
    const pauseId = 'p2222222222222222222222222222222';

    const makeTransportApi = (overrides?: Partial<AuditFlowApi>) => {
      const fx = makeFixturesForUi();
      const createAgentTask = vi.fn(async (_sid: string, payload: any) => ({
        task_id: taskId,
        generation: payload.generation,
        state: 'RUNNING' as const,
        snapshot: payload.snapshot,
      }));
      const submitAgentCandidates = vi.fn(async (_sid: string, _tid: string, payload: any) => ({
        task_id: taskId,
        generation: payload.generation,
        state: 'WAITING_INPUT' as const,
      }));
      const getAgentTaskStatus = vi.fn(async (_sid: string, _tid: string, generation: number) => ({
        task_id: taskId,
        generation,
        state: 'WAITING_INPUT' as const,
        pause_id: pauseId,
        remaining_ms: 25_000,
        slots: [1, 2],
      }));
      const resumeAuditTask = vi.fn(async (_sid: string, _tid: string, payload: any) => {
        if (payload.action === 'keep_pending') {
          return {
            task_id: taskId,
            generation: payload.generation,
            state: 'DONE' as const,
            action: 'keep_pending' as const,
            pending_slots: [1, 2],
          };
        }
        return {
          task_id: taskId,
          generation: payload.generation,
          state: 'CANCELLED' as const,
          action: payload.action as 'reselect' | 'cancel',
          pending_slots: [] as [],
        };
      });
      const cancelAgentTask = vi.fn(async (_sid: string, _tid: string, generation: number) => ({
        task_id: taskId,
        generation,
        state: 'CANCELLED' as const,
      }));
      const releaseAgentTask = vi.fn(async () => ({ released: true as const }));

      const api: AuditFlowApi = {
        ...fx.api,
        createAgentTask,
        submitAgentCandidates,
        getAgentTaskStatus,
        resumeAuditTask,
        cancelAgentTask,
        releaseAgentTask,
        ...overrides,
      };
      return {
        ...fx,
        api,
        spies: {
          createAgentTask,
          submitAgentCandidates,
          getAgentTaskStatus,
          resumeAuditTask,
          cancelAgentTask,
          releaseAgentTask,
        },
      };
    };

    // 1. WAITING_INPUT -> keep_pending stays pending (never confirmed), then v3->v4 triggers cancel + release
    const fx1 = makeTransportApi();
    const ctrlRef1: { current: AuditFlowController | null } = { current: null };
    const { unmount } = render(
      <AuditView
        api={fx1.api}
        knowledgeBases={fx1.kbs as any}
        documents={fx1.docs as any}
        meetings={fx1.meetings as any}
        controllerRef={ctrlRef1}
        initialSelection={{
          kbId: fx1.mat.kb.kb_id,
          oldDocId: 'doc_w29_v1',
          meetingId: fx1.mat.meeting.meeting_id,
          meetingOffset: 0,
          newDocId: 'doc_w29_v3',
        }}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
    await waitFor(() => expect(screen.getByRole('region', { name: '人审分流操作' })).toBeInTheDocument());

    fireEvent.click(screen.getByRole('button', { name: '保留待核' }));
    await waitFor(() => expect(screen.getByText('已保留待核项，未升格为已确认事实。')).toBeInTheDocument());
    expect(fx1.spies.resumeAuditTask).toHaveBeenCalledWith(
      expect.any(String),
      taskId,
      expect.objectContaining({ pause_id: pauseId, action: 'keep_pending' }),
    );
    expect(ctrlRef1.current?.getState().status).toBe('kept_pending');
    expect(ctrlRef1.current?.getState().items.every((i) => i.verdict !== 'verified')).toBe(true);

    // Switch v3 -> v4 MUST call cancelAgentTask + releaseAgentTask on prior activeTask
    fireEvent.change(screen.getByLabelText('会后新稿'), { target: { value: 'doc_w29_v4' } });
    await waitFor(() => expect(fx1.spies.cancelAgentTask).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(fx1.spies.releaseAgentTask).toHaveBeenCalledTimes(1));
    expect(fx1.spies.cancelAgentTask).toHaveBeenCalledWith(expect.any(String), taskId, expect.any(Number));
    expect(fx1.spies.releaseAgentTask).toHaveBeenCalledWith(expect.any(String), taskId, expect.any(Number));
    unmount();

    // 2. WAITING_INPUT -> reselect & cancel
    for (const [btnLabel, expectedAction] of [
      ['重新选材', 'reselect'],
      ['取消', 'cancel'],
    ] as const) {
      const fxRC = makeTransportApi();
      const ctrlRC: { current: AuditFlowController | null } = { current: null };
      const view = render(
        <AuditView
          api={fxRC.api}
          knowledgeBases={fxRC.kbs as any}
          documents={fxRC.docs as any}
          meetings={fxRC.meetings as any}
          controllerRef={ctrlRC}
          initialSelection={{
            kbId: fxRC.mat.kb.kb_id,
            oldDocId: 'doc_w29_v1',
            meetingId: fxRC.mat.meeting.meeting_id,
            meetingOffset: 0,
            newDocId: 'doc_w29_v3',
          }}
        />,
      );
      fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
      await waitFor(() => expect(screen.getByRole('region', { name: '人审分流操作' })).toBeInTheDocument());
      fireEvent.click(screen.getByRole('button', { name: btnLabel }));
      await waitFor(() => expect(fxRC.spies.resumeAuditTask).toHaveBeenCalledWith(
        expect.any(String),
        taskId,
        expect.objectContaining({ pause_id: pauseId, action: expectedAction }),
      ));
      await waitFor(() => expect(ctrlRC.current?.getState().status).toBe('cancelled'));
      expect(ctrlRC.current?.getState().items).toHaveLength(0);
      expect(ctrlRC.current?.getState().activeTask).toBeNull();
      view.unmount();
    }

    // 3. 409 AGENT_STALE clears snapshot, items, localSuggestions, and activeTask
    const fxStale = makeTransportApi({
      submitAgentCandidates: vi.fn(async () => {
        throw new ApiClientError('stale snapshot', 409, 'AGENT_STALE');
      }),
    });
    const ctrlStale: { current: AuditFlowController | null } = { current: null };
    const staleView = render(
      <AuditView
        api={fxStale.api}
        knowledgeBases={fxStale.kbs as any}
        documents={fxStale.docs as any}
        meetings={fxStale.meetings as any}
        controllerRef={ctrlStale}
        initialSelection={{
          kbId: fxStale.mat.kb.kb_id,
          oldDocId: 'doc_w29_v1',
          meetingId: fxStale.mat.meeting.meeting_id,
          meetingOffset: 0,
          newDocId: 'doc_w29_v3',
        }}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
    await waitFor(() => expect(ctrlStale.current?.getState().status).toBe('stale'));
    expect(ctrlStale.current?.getState().snapshot).toBeNull();
    expect(ctrlStale.current?.getState().items).toHaveLength(0);
    expect(ctrlStale.current?.getState().localSuggestions).toEqual({});
    expect(ctrlStale.current?.getState().activeTask).toBeNull();
    staleView.unmount();

    // 4. openEvidenceWithReverify hides raw quote text on content mutation AND reader throw
    const secretQuote = '只在这次秒杀活动里试。到期还没付的，关单后马上把库存放回去。';
    const fxMut = makeTransportApi();
    const ctrlMut: { current: AuditFlowController | null } = { current: null };
    const mutView = render(
      <AuditView
        api={fxMut.api}
        knowledgeBases={fxMut.kbs as any}
        documents={fxMut.docs as any}
        meetings={fxMut.meetings as any}
        controllerRef={ctrlMut}
        initialSelection={{
          kbId: fxMut.mat.kb.kb_id,
          oldDocId: 'doc_w29_v1',
          meetingId: fxMut.mat.meeting.meeting_id,
          meetingOffset: 0,
          newDocId: 'doc_w29_v3',
        }}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
    await waitFor(() => expect(screen.getByLabelText('三栏对照视图')).toBeInTheDocument());

    // Mutate v3 content in place before clicking 定位原文
    fxMut.docMap.get('doc_w29_v3').chunks[0].content += '（已被篡改）';
    const locateBtns = screen.getAllByRole('button', { name: '定位原文' });
    fireEvent.click(locateBtns[0]!);
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('原文复读失败或任务已失效'));
    expect(ctrlMut.current?.getState().evidenceStatus).toBe('stale');
    expect(ctrlMut.current?.getState().snapshot).toBeNull();
    const dialogMut = screen.getByRole('dialog');
    expect(dialogMut.textContent).not.toContain(secretQuote);
    mutView.unmount();

    const fxThrow = makeTransportApi();
    const ctrlThrow: { current: AuditFlowController | null } = { current: null };
    const throwView = render(
      <AuditView
        api={fxThrow.api}
        knowledgeBases={fxThrow.kbs as any}
        documents={fxThrow.docs as any}
        meetings={fxThrow.meetings as any}
        controllerRef={ctrlThrow}
        initialSelection={{
          kbId: fxThrow.mat.kb.kb_id,
          oldDocId: 'doc_w29_v1',
          meetingId: fxThrow.mat.meeting.meeting_id,
          meetingOffset: 0,
          newDocId: 'doc_w29_v3',
        }}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
    await waitFor(() => expect(screen.getByLabelText('三栏对照视图')).toBeInTheDocument());

    (fxThrow.api.getDocumentDetail as ReturnType<typeof vi.fn>).mockRejectedValueOnce(new Error('network boom'));
    fireEvent.click(screen.getAllByRole('button', { name: '定位原文' })[0]!);
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('原文复读失败或任务已失效'));
    expect(ctrlThrow.current?.getState().evidenceStatus).toBe('error');
    expect(screen.getByRole('dialog').textContent).not.toContain(secretQuote);
    throwView.unmount();
  });

  it('B3-H1: late v3 reselect/cancel resume response does NOT wipe loaded v4 state', async () => {
    for (const action of ['reselect', 'cancel'] as const) {
      const fx = makeFixturesForUi();
      let resolveOldResume!: (v: any) => void;
      const pendingOldResume = new Promise<any>((resolve) => {
        resolveOldResume = resolve;
      });
      let createCount = 0;
      const api: AuditFlowApi = {
        ...fx.api,
        createAgentTask: vi.fn(async (_sid, payload: any) => {
          createCount += 1;
          return {
            task_id: createCount === 1 ? 'a'.repeat(32) : 'b'.repeat(32),
            generation: payload.generation,
            state: 'RUNNING' as const,
            snapshot: payload.snapshot,
          };
        }),
        submitAgentCandidates: vi.fn(async (_sid, tid, payload: any) => ({
          task_id: tid,
          generation: payload.generation,
          state: 'WAITING_INPUT' as const,
        })),
        getAgentTaskStatus: vi.fn(async (_sid, tid, generation: number) => ({
          task_id: tid,
          generation,
          state: 'WAITING_INPUT' as const,
          pause_id: 'p'.repeat(32),
          remaining_ms: 20_000,
          slots: [1, 7],
        })),
        resumeAuditTask: vi.fn(async (_sid, tid) => {
          if (tid === 'a'.repeat(32)) return pendingOldResume;
          return {
            task_id: tid,
            generation: 2,
            state: 'CANCELLED' as const,
            action,
            pending_slots: [] as [],
          };
        }),
        cancelAgentTask: vi.fn(async (_sid, tid, generation: number) => ({
          task_id: tid,
          generation,
          state: 'CANCELLED' as const,
        })),
        releaseAgentTask: vi.fn(async () => ({ released: true as const })),
      };

      const ctrlRef: { current: AuditFlowController | null } = { current: null };
      const view = render(
        <AuditView
          api={api}
          knowledgeBases={fx.kbs as any}
          documents={fx.docs as any}
          meetings={fx.meetings as any}
          controllerRef={ctrlRef}
          initialSelection={{
            kbId: fx.mat.kb.kb_id,
            oldDocId: 'doc_w29_v1',
            meetingId: fx.mat.meeting.meeting_id,
            meetingOffset: 0,
            newDocId: 'doc_w29_v3',
          }}
        />,
      );

      fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
      await waitFor(() => expect(ctrlRef.current?.getState().status).toBe('waiting_input'));

      // Start v3 resume (stays in-flight)
      const oldResumePromise = ctrlRef.current!.resumeAudit(api, action);

      // Switch to v4 and load v4 completely
      fireEvent.change(screen.getByLabelText('会后新稿'), { target: { value: 'doc_w29_v4' } });
      fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
      await waitFor(() => expect(ctrlRef.current?.getState().activeTask?.taskId).toBe('b'.repeat(32)));
      const v4ItemCount = ctrlRef.current!.getState().items.length;
      expect(v4ItemCount).toBeGreaterThan(0);

      // Now let old v3 resume resolve
      resolveOldResume({
        task_id: 'a'.repeat(32),
        generation: 1,
        state: 'CANCELLED',
        action,
        pending_slots: [],
      });
      await oldResumePromise;

      // v4 MUST remain completely intact
      expect(ctrlRef.current?.getState().status).toBe('waiting_input');
      expect(ctrlRef.current?.getState().activeTask?.taskId).toBe('b'.repeat(32));
      expect(ctrlRef.current?.getState().items).toHaveLength(v4ItemCount);
      expect(ctrlRef.current?.getState().snapshot?.scope.new_doc.doc_id).toBe('doc_w29_v4');
      view.unmount();
    }
  });

  it('B3-H2: late v3 evidence reverify STALE does NOT overwrite loaded v4 state', async () => {
    const fx = makeFixturesForUi();
    let rejectOldRead!: (err: unknown) => void;
    let firstDetailRead = true;
    let stallOldReverify = false;
    const origDetail = fx.api.getDocumentDetail as ReturnType<typeof vi.fn>;
    fx.api.getDocumentDetail = vi.fn(async (docId: string) => {
      if (stallOldReverify && firstDetailRead && docId === 'doc_w29_v1') {
        firstDetailRead = false;
        return new Promise((_resolve, reject) => {
          rejectOldRead = reject;
        });
      }
      return origDetail(docId);
    }) as any;

    const ctrlRef: { current: AuditFlowController | null } = { current: null };
    const view = render(
      <AuditView
        api={fx.api}
        knowledgeBases={fx.kbs as any}
        documents={fx.docs as any}
        meetings={fx.meetings as any}
        controllerRef={ctrlRef}
        initialSelection={{
          kbId: fx.mat.kb.kb_id,
          oldDocId: 'doc_w29_v1',
          meetingId: fx.mat.meeting.meeting_id,
          meetingOffset: 0,
          newDocId: 'doc_w29_v3',
        }}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
    await waitFor(() => expect(ctrlRef.current?.getState().items.length).toBeGreaterThan(0));
    const v3ItemId = ctrlRef.current!.getState().items[0]!.id;

    // Trigger stalled v3 evidence reverify
    stallOldReverify = true;
    const oldEvidencePromise = ctrlRef.current!.openEvidenceWithReverify(fx.api, v3ItemId);
    await waitFor(() => expect(rejectOldRead).toBeTypeOf('function'));

    // Switch to v4 and load v4
    stallOldReverify = false;
    fireEvent.change(screen.getByLabelText('会后新稿'), { target: { value: 'doc_w29_v4' } });
    fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
    await waitFor(() => expect(ctrlRef.current?.getState().snapshot?.scope.new_doc.doc_id).toBe('doc_w29_v4'));
    expect(ctrlRef.current?.getState().status).toBe('ready');

    // Now reject old v3 reverify with STALE
    await act(async () => {
      rejectOldRead(new AuditSnapshotError('STALE', 'old doc changed'));
      await oldEvidencePromise;
    });

    // v4 state and closed dialog MUST stay untouched
    expect(ctrlRef.current?.getState().status).toBe('ready');
    expect(ctrlRef.current?.getState().evidenceStatus).toBe('closed');
    expect(ctrlRef.current?.getState().snapshot?.scope.new_doc.doc_id).toBe('doc_w29_v4');
    view.unmount();
  });

  it('H-1: resumeAudit(keep_pending) still works after a prior STALE reverify and ignores late v3 keep_pending', async () => {
    const fx = makeFixturesForUi();
    let createCount = 0;
    let resolveLateKeep!: (v: any) => void;
    const lateKeepPromise = new Promise<any>((resolve) => {
      resolveLateKeep = resolve;
    });
    const api: AuditFlowApi = {
      ...fx.api,
      createAgentTask: vi.fn(async (_sid, payload: any) => {
        createCount += 1;
        return {
          task_id: String(createCount).repeat(32),
          generation: payload.generation,
          state: 'RUNNING' as const,
          snapshot: payload.snapshot,
        };
      }),
      submitAgentCandidates: vi.fn(async (_sid, tid, payload: any) => ({
        task_id: tid,
        generation: payload.generation,
        state: 'WAITING_INPUT' as const,
      })),
      getAgentTaskStatus: vi.fn(async (_sid, tid, generation: number) => ({
        task_id: tid,
        generation,
        state: 'WAITING_INPUT' as const,
        pause_id: 'p'.repeat(32),
        remaining_ms: 20_000,
        slots: [1, 7],
      })),
      resumeAuditTask: vi.fn(async (_sid, tid, payload: any) => {
        if (tid === '2'.repeat(32)) return lateKeepPromise;
        return {
          task_id: tid,
          generation: payload.generation,
          state: 'DONE' as const,
          action: 'keep_pending' as const,
          pending_slots: [1, 7],
        };
      }),
      cancelAgentTask: vi.fn(async (_sid, tid, generation: number) => ({
        task_id: tid,
        generation,
        state: 'CANCELLED' as const,
      })),
      releaseAgentTask: vi.fn(async () => ({ released: true as const })),
    };

    const ctrlRef: { current: AuditFlowController | null } = { current: null };
    const view = render(
      <AuditView
        api={api}
        knowledgeBases={fx.kbs as any}
        documents={fx.docs as any}
        meetings={fx.meetings as any}
        controllerRef={ctrlRef}
        initialSelection={{
          kbId: fx.mat.kb.kb_id,
          oldDocId: 'doc_w29_v1',
          meetingId: fx.mat.meeting.meeting_id,
          meetingOffset: 0,
          newDocId: 'doc_w29_v3',
        }}
      />,
    );

    // 1. Load v3, mutate content, trigger STALE via openEvidenceWithReverify
    fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
    await waitFor(() => expect(ctrlRef.current?.getState().status).toBe('waiting_input'));
    const origV3 = fx.docMap.get('doc_w29_v3').chunks[0].content;
    fx.docMap.get('doc_w29_v3').chunks[0].content += '（变更）';
    fireEvent.click(screen.getAllByRole('button', { name: '定位原文' })[0]!);
    await waitFor(() => expect(ctrlRef.current?.getState().status).toBe('stale'));

    // 2. Restore v3 and reload (snapshotCtrl.generation and sessionCtrl.generation now differ!)
    fx.docMap.get('doc_w29_v3').chunks[0].content = origV3;
    fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
    await waitFor(() => expect(ctrlRef.current?.getState().activeTask?.taskId).toBe('2'.repeat(32)));

    // First verify synchronous keep_pending works after reload (start a fresh task #3 on v3)
    let pLate!: Promise<void>;
    await act(async () => {
      pLate = ctrlRef.current!.resumeAudit(api, 'keep_pending');
    });

    // Switch to v4 before task #2's keep_pending resolves
    fireEvent.change(screen.getByLabelText('会后新稿'), { target: { value: 'doc_w29_v4' } });
    fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
    await waitFor(() => expect(ctrlRef.current?.getState().activeTask?.taskId).toBe('3'.repeat(32)));

    await act(async () => {
      resolveLateKeep({
        task_id: '2'.repeat(32),
        generation: 2,
        state: 'DONE',
        action: 'keep_pending',
        pending_slots: [1, 7],
      });
      await pLate;
    });
    // v4 must still be waiting_input (late v3 keep_pending ignored)
    expect(ctrlRef.current?.getState().status).toBe('waiting_input');
    expect(ctrlRef.current?.getState().activeTask?.taskId).toBe('3'.repeat(32));

    // Clicking 保留待核 on task #3 (mismatched snapshot/session gen counters) MUST succeed!
    fireEvent.click(screen.getByRole('button', { name: '保留待核' }));
    await waitFor(() => expect(ctrlRef.current?.getState().status).toBe('kept_pending'));
    expect(ctrlRef.current?.getState().activeTask?.pendingSlots).toEqual([1, 7]);
    view.unmount();
  });

  it('H-2: closeEvidence() during in-flight STALE reverify transitions to stale instead of deadlocking on loading', async () => {
    const fx = makeFixturesForUi();
    let releaseDetail!: () => void;
    let shouldStall = false;
    const origDetail = fx.api.getDocumentDetail as ReturnType<typeof vi.fn>;
    fx.api.getDocumentDetail = vi.fn(async (docId: string) => {
      if (shouldStall && docId === 'doc_w29_v3') {
        shouldStall = false;
        await new Promise<void>((resolve) => {
          releaseDetail = resolve;
        });
        const mutated = structuredClone(await origDetail(docId));
        mutated.chunks[0].content += '（并发修改）';
        return mutated;
      }
      return origDetail(docId);
    }) as any;

    const ctrlRef: { current: AuditFlowController | null } = { current: null };
    const view = render(
      <AuditView
        api={fx.api}
        knowledgeBases={fx.kbs as any}
        documents={fx.docs as any}
        meetings={fx.meetings as any}
        controllerRef={ctrlRef}
        initialSelection={{
          kbId: fx.mat.kb.kb_id,
          oldDocId: 'doc_w29_v1',
          meetingId: fx.mat.meeting.meeting_id,
          meetingOffset: 0,
          newDocId: 'doc_w29_v3',
        }}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
    await waitFor(() => expect(ctrlRef.current?.getState().status).toBe('ready'));

    shouldStall = true;
    fireEvent.click(screen.getAllByRole('button', { name: '定位原文' })[0]!);
    await waitFor(() => expect(releaseDetail).toBeTypeOf('function'));

    // Close dialog BEFORE stalled reverify finishes
    fireEvent.click(screen.getByRole('button', { name: '关闭' }));
    expect(ctrlRef.current?.getState().evidenceStatus).toBe('closed');

    // Now let mutated read finish -> must land on 'stale', NOT deadlocked on 'loading'
    await act(async () => {
      releaseDetail();
    });
    await waitFor(() => expect(ctrlRef.current?.getState().status).toBe('stale'));
    expect(ctrlRef.current?.getState().evidenceStatus).toBe('closed');
    expect(screen.getByRole('button', { name: '开始三方核查' })).not.toBeDisabled();
    view.unmount();
  });

  it('B3-M1: Escape closes EvidenceDialog first without closing AgentPrepareWorkspace', async () => {
    const fx = makeFixturesForUi();
    const onCloseWorkspace = vi.fn();
    const w29Cap = {
      version: 'w29.1' as const,
      prepare: true as const,
      watch: true as const,
      max_topics: 6 as const,
      audit: true as const,
      audit_max_clauses: 120 as const,
      audit_max_weak_clues: 3 as const,
    };

    render(
      <AgentPrepareWorkspace
        capabilities={w29Cap}
        onClose={onCloseWorkspace}
        agentBuildEnabled
        auditBuildEnabled
        auditProps={{
          api: fx.api,
          knowledgeBases: fx.kbs as any,
          documents: fx.docs as any,
          meetings: fx.meetings as any,
          initialSelection: {
            kbId: fx.mat.kb.kb_id,
            oldDocId: 'doc_w29_v1',
            meetingId: fx.mat.meeting.meeting_id,
            meetingOffset: 0,
            newDocId: 'doc_w29_v3',
          },
        }}
      />,
    );

    fireEvent.click(screen.getByRole('tab', { name: '三方核查' }));
    fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
    await waitFor(() => expect(screen.getAllByRole('button', { name: '定位原文' }).length).toBeGreaterThan(0));

    fireEvent.click(screen.getAllByRole('button', { name: '定位原文' })[0]!);
    await waitFor(() => expect(screen.getByRole('dialog')).toBeInTheDocument());

    // First Escape closes only EvidenceDialog
    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(onCloseWorkspace).not.toHaveBeenCalled();

    // Second Escape closes AgentPrepareWorkspace
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onCloseWorkspace).toHaveBeenCalledTimes(1);
  });

  it('B3-B1 / U3: real LocalCoreApiClient handles 7-item default v3 fixture with WAITING_INPUT slot 7', async () => {
    const fx = makeFixturesForUi();
    const taskId = '1'.repeat(32);
    const pauseId = '2'.repeat(32);

    const fetchFn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? 'GET';
      const body = init?.body ? JSON.parse(String(init.body)) : {};

      if (url.endsWith('/api/v1/agent/tasks') && method === 'POST') {
        return new Response(
          JSON.stringify({
            task_id: taskId,
            generation: body.generation,
            state: 'RUNNING',
            snapshot: body.snapshot,
          }),
          { status: 201, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.endsWith(`/api/v1/agent/tasks/${taskId}/candidates`) && method === 'POST') {
        expect(body.items.length).toBeGreaterThanOrEqual(7);
        return new Response(
          JSON.stringify({ task_id: taskId, generation: body.generation, state: 'WAITING_INPUT' }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.endsWith(`/api/v1/agent/tasks/${taskId}`) && method === 'GET') {
        return new Response(
          JSON.stringify({
            task_id: taskId,
            generation: 1,
            state: 'WAITING_INPUT',
            pause_id: pauseId,
            remaining_ms: 90_000,
            slots: [1, 2, 3, 4, 5, 6, 7],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.endsWith(`/api/v1/agent/tasks/${taskId}/resume`) && method === 'POST') {
        return new Response(
          JSON.stringify({
            task_id: taskId,
            generation: body.generation,
            state: 'DONE',
            action: 'keep_pending',
            pending_slots: [1, 2, 3, 4, 5, 6, 7],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.endsWith(`/api/v1/agent/tasks/${taskId}/cancel`) && method === 'POST') {
        return new Response(
          JSON.stringify({ task_id: taskId, generation: body.generation, state: 'CANCELLED' }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.endsWith(`/api/v1/agent/tasks/${taskId}`) && method === 'DELETE') {
        return new Response(JSON.stringify({ released: true }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      throw new Error(`Unexpected fetch: ${method} ${url}`);
    });

    const realClient = new LocalCoreApiClient({ baseUrl: 'http://127.0.0.1:8000', token: 'tok', fetchFn });
    const api: AuditFlowApi = {
      ...fx.api,
      createAgentTask: (...args) => realClient.createAgentTask(...args),
      submitAgentCandidates: (...args) => realClient.submitAgentCandidates(...args),
      getAgentTaskStatus: (...args) => realClient.getAgentTaskStatus(...args),
      resumeAuditTask: (...args) => realClient.resumeAuditTask(...args),
      cancelAgentTask: (...args) => realClient.cancelAgentTask(...args),
      releaseAgentTask: (...args) => realClient.releaseAgentTask(...args),
    };

    const ctrlRef: { current: AuditFlowController | null } = { current: null };
    const view = render(
      <AuditView
        api={api}
        knowledgeBases={fx.kbs as any}
        documents={fx.docs as any}
        meetings={fx.meetings as any}
        controllerRef={ctrlRef}
        initialSelection={{
          kbId: fx.mat.kb.kb_id,
          oldDocId: 'doc_w29_v1',
          meetingId: fx.mat.meeting.meeting_id,
          meetingOffset: 0,
          newDocId: 'doc_w29_v3',
        }}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: '开始三方核查' }));
    await waitFor(() => expect(ctrlRef.current?.getState().status).toBe('waiting_input'));
    expect(ctrlRef.current?.getState().activeTask?.pendingSlots).toEqual([1, 2, 3, 4, 5, 6, 7]);

    fireEvent.click(screen.getByRole('button', { name: '保留待核' }));
    await waitFor(() => expect(ctrlRef.current?.getState().status).toBe('kept_pending'));
    expect(ctrlRef.current?.getState().activeTask?.pendingSlots).toEqual([1, 2, 3, 4, 5, 6, 7]);
    view.unmount();
  });
});
