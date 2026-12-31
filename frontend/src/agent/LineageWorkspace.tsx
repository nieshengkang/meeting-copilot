import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Button, Dialog, DialogContent, DialogDescription, DialogTitle } from '../components/ui';
import { buildCrossMeetingLineage, type LineageBuildResult } from '../review/agent/lineage';
import type { LocalCoreApiClient } from '../services/apiClient';
import {
  AgentContractError, classifyAgentError, type AgentStatusResponse, type LineageCandidateRef,
  type LineageResumeAction,
} from './api';
import { Coach } from './Coach';
import { PriorPicker } from './PriorPicker';
import { AGENT_OP_TIMEOUT_MS, AgentSessionController, createAgentSessionId, type AgentOperationHandle } from './session';
import { Timeline } from './Timeline';
import {
  LineageSnapshotError, loadLineageSnapshot, sameMeetingMeta,
  type LineageLoadedMeeting, type LineageMeetingChoice, type LineageScopeSelection,
} from './topicScope';

export type LineageApi = Pick<LocalCoreApiClient,
  'listMeetings' | 'getMeetingUtterances' | 'getMeetingSegments' | 'createAgentTask' |
  'submitAgentCandidates' | 'getAgentTaskStatus' | 'resumeLineageTask' |
  'cancelAgentTask' | 'releaseAgentTask'>;

type View = 'history-line' | 'coach';
type Pause = Extract<AgentStatusResponse, { state: 'WAITING_INPUT' }>;

interface Props {
  api: LineageApi | null;
  meetings: LineageMeetingChoice[];
  view: View;
  onJumpToSource?: (ref: LineageCandidateRef) => void;
}

interface Run {
  api: LineageApi;
  op: AgentOperationHandle;
  selection: LineageScopeSelection;
  taskId?: string;
  verification?: AbortController;
  expiry?: ReturnType<typeof setTimeout>;
}

interface Review {
  run: Run;
  snapshot: string;
  selected: LineageLoadedMeeting[];
  result: LineageBuildResult;
  pause?: Pause;
  view: View;
}

const STALE = '已选会议发生变化或已删除，已清空脉络和复习内容，请重新选择。';
const TIMEOUT = '跨会核查超时，已取消本次加载，请重试。';

/** Release only this task. A late create can resolve after a different selection has won. */
async function release(run: Run, cancel: boolean) {
  const { api, taskId, op: { sessionId, generation } } = run;
  if (!taskId) return;
  run.taskId = undefined;
  if (cancel) {
    try { await api.cancelAgentTask(sessionId, taskId, generation); } catch { /* expired or offline */ }
  }
  try { await api.releaseAgentTask(sessionId, taskId, generation); } catch { /* server TTL */ }
}

/** Server slots are projection-relative. Bind them back to the original entries by ID. */
function markPending(result: LineageBuildResult, slots: number[]): LineageBuildResult {
  const byId = new Map(result.entries.map((entry) => [entry.id, entry]));
  const entries = result.entries.map((entry) => {
    if (!slots.includes(entry.slot) || entry.status !== 'active') return entry;
    const pending = {
      ...entry, status: 'ambiguous' as const, state: 'uncertain' as const,
      caution: entry.caution ?? '同一依据涉及不同结论，仍需核对。',
    };
    byId.set(entry.id, pending);
    return pending;
  });
  // Preserve full-selection withdrawals and conflicts. Unsubmitted entries cannot grant scoring.
  const allStageAEntries = result.allStageAEntries.map((entry) => byId.get(entry.id) ?? {
    ...entry, caution: entry.caution ?? '该项不在本次核查结果内，仅供查阅。',
  });
  return { ...result, entries, allStageAEntries };
}

export function LineageWorkspace({ api, meetings, view, onJumpToSource }: Props) {
  const [currentId, setCurrentId] = useState('');
  const [priorIds, setPriorIds] = useState<string[]>([]);
  const [topic, setTopic] = useState('');
  const [review, setReview] = useState<Review | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<{ title: string; speaker: string; text: string } | null>(null);
  const active = useRef<Run | null>(null);

  const stop = useCallback(() => {
    const run = active.current;
    active.current = null;
    if (!run) return;
    clearTimeout(run.expiry);
    run.op.abort();
    run.verification?.abort();
    void release(run, true);
  }, []);
  const clear = useCallback((message: string | null = null) => {
    stop();
    setBusy(false);
    setPreview(null);
    setReview(null);
    setError(message);
  }, [stop]);
  const [session] = useState(() => new AgentSessionController({ onTimeout: () => clear(TIMEOUT) }));
  useLayoutEffect(() => stop, [stop]);

  // A catalog refresh for unrelated meetings must not disturb the selected scope.
  useLayoutEffect(() => {
    const run = active.current;
    if (!run) return;
    const selected = [run.selection.current, ...run.selection.prior];
    if (run.api !== api || selected.some((m) => !meetings.some(
      (next) => next.offset === m.offset && sameMeetingMeta(next, m),
    ))) {
      clear(STALE);
      setCurrentId('');
      setPriorIds([]);
    }
  }, [api, meetings, clear]);

  async function load() {
    clear();
    const current = meetings.find((m) => m.id === currentId);
    const prior = meetings.filter((m) => priorIds.includes(m.id));
    if (!api || !current || prior.length !== priorIds.length) {
      setError('无法读取已选会议，请刷新目录后重新选择。');
      return;
    }
    const op = session.beginOperation();
    const { generation, sessionId, signal } = op;
    const run: Run = { op, api, selection: { current, prior, topic } };
    active.current = run;
    setBusy(true);
    try {
      const loaded = await loadLineageSnapshot(api, run.selection, generation, signal);
      if (!op.isCurrent()) return;
      const { snapshot, scope } = loaded;
      const selected = [loaded.current, ...loaded.prior];
      const created = await api.createAgentTask(sessionId, {
        kind: 'lineage', request_id: createAgentSessionId(), generation, scope, snapshot,
      }, signal);
      run.taskId = created.task_id;
      if (!op.isCurrent()) {
        void release(run, true);
        return;
      }
      if (created.snapshot !== snapshot || created.generation !== generation) throw new AgentContractError();
      const result = buildCrossMeetingLineage({
        selectedMeetings: selected, topic: scope.topic, currentMeetingId: current.id, catalogMeetings: meetings,
      });
      let pause: Pause | undefined;
      if (result.candidates.length) {
        const submitted = await api.submitAgentCandidates(sessionId, created.task_id, {
          generation, snapshot, items: result.candidates,
        }, signal);
        if (!op.isCurrent()) return;
        if (submitted.state === 'WAITING_INPUT') {
          const status = await api.getAgentTaskStatus(sessionId, created.task_id, generation, signal);
          if (!op.isCurrent()) return;
          if (status.state !== 'WAITING_INPUT') {
            clear(status.state === 'STALE' ? STALE : '核查任务已失效，请重新加载。');
            return;
          }
          pause = status;
          run.expiry = setTimeout(() => {
            if (active.current === run) clear('等待核对已过期，请重新加载。');
          }, status.remaining_ms);
        } else if (submitted.state !== 'DONE') {
          throw new AgentContractError();
        }
      }
      // Empty candidate arrays are forbidden. Retire the validated task without submitting one.
      if (!pause) void release(run, !result.candidates.length);
      setReview({ run, selected, snapshot, view, pause, result: markPending(result, pause?.slots ?? []) });
      setBusy(false);
    } catch (err) {
      if (op.isCurrent()) clear(err instanceof LineageSnapshotError ? err.message : classifyAgentError(err).message);
    } finally {
      op.finish();
    }
  }

  async function resolve(action: LineageResumeAction) {
    if (!review?.pause || busy) return;
    const { run, pause, snapshot } = review;
    const { op, taskId } = run;
    if (!taskId || active.current !== run) return;
    run.verification?.abort();
    setBusy(true);
    const timeout = setTimeout(() => { if (active.current === run) clear(TIMEOUT); }, AGENT_OP_TIMEOUT_MS);
    try {
      const response = await run.api.resumeLineageTask(op.sessionId, taskId, {
        generation: op.generation, snapshot, pause_id: pause.pause_id, action,
      }, op.signal);
      if (!op.isCurrent()) return;
      clearTimeout(run.expiry);
      void release(run, false);
      if (action !== 'keep_pending') {
        clear();
        if (action === 'reselect') {
          setCurrentId('');
          setPriorIds([]);
        }
        return;
      }
      if (response.state !== 'DONE' || response.action !== action) throw new AgentContractError();
      setReview({ ...review, pause: undefined });
      setBusy(false);
    } catch (err) {
      if (op.isCurrent()) clear(classifyAgentError(err).message);
    } finally {
      clearTimeout(timeout);
    }
  }

  // The server retires terminal tasks. Re-read the selected snapshot before each later use.
  const verify = useCallback(async () => {
    if (!review || busy || active.current !== review.run) return false;
    const { run } = review;
    run.verification?.abort();
    const controller = new AbortController();
    run.verification = controller;
    const { signal } = controller;
    const timeout = setTimeout(() => { if (!signal.aborted) clear(TIMEOUT); }, AGENT_OP_TIMEOUT_MS);
    try {
      const fresh = await loadLineageSnapshot(run.api, run.selection, run.op.generation, signal);
      if (signal.aborted || active.current !== run) return false;
      if (fresh.snapshot !== review.snapshot) {
        clear(STALE);
        return false;
      }
      return true;
    } catch {
      if (!signal.aborted) clear('无法复核已选会议，已清空脉络和复习内容，请重新加载。');
      return false;
    } finally {
      clearTimeout(timeout);
    }
  }, [review, busy, clear]);

  useLayoutEffect(() => {
    if (!review || busy || review.view === view) return;
    setPreview(null);
    void verify().then((verified) => {
      if (verified && active.current === review.run) setReview({ ...review, view });
    });
    return () => review.run.verification?.abort();
  }, [review, view, busy, verify]);
  useEffect(() => {
    if (!review || busy || review.view !== view) return;
    const onFocus = () => { void verify(); };
    window.addEventListener('focus', onFocus);
    return () => window.removeEventListener('focus', onFocus);
  }, [review, view, busy, verify]);

  async function jump(ref: LineageCandidateRef) {
    if (!review || !await verify()) return;
    const source = review.selected.find((m) => m.meeting.id === ref.meeting_id);
    const row = source?.utterances[ref.row];
    if (!source || !row || row.utterance_id !== ref.utterance_id) return clear(STALE);
    if (onJumpToSource) {
      onJumpToSource({ meeting_id: ref.meeting_id, row: ref.row, utterance_id: ref.utterance_id });
    } else {
      setPreview({ title: source.meeting.title, speaker: row.speaker_name, text: row.text });
    }
  }

  const visible = !busy && review?.view === view ? review : null;
  return (
    <div className="space-y-4" data-testid={`w30-workspace-${view}`}>
      <PriorPicker
        meetings={meetings}
        currentMeetingId={currentId}
        selectedPriorIds={priorIds}
        topic={topic}
        onCurrentMeetingChange={(id) => {
          setCurrentId(id);
          setPriorIds((prev) => prev.filter((p) => p !== id));
        }}
        onPriorIdsChange={setPriorIds}
        onTopicChange={setTopic}
        onInvalidate={clear}
        onSubmit={load}
        disabled={!api}
        error={error}
      />
      {busy || (review && !visible) ? (
        <p role="status">正在核对已选会议…</p>
      ) : null}
      {visible?.pause && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span role="status">有 {visible.pause.slots.length} 项需要人工核对，保留待核后可继续复习。</span>
          <Button size="sm" onClick={() => void resolve('keep_pending')}>保留待核</Button>
          <Button size="sm" variant="ghost" onClick={() => void resolve('reselect')}>重新选会</Button>
          <Button size="sm" variant="ghost" onClick={() => void resolve('cancel')}>取消核查</Button>
        </div>
      )}
      {visible && (view === 'history-line' || visible.pause ? (
        <Timeline result={visible.result} onJumpToSource={jump} onVerifySource={verify} />
      ) : (
        <Coach
          api={api}
          selectedMeetings={visible.selected}
          lineageResult={visible.result}
          topic={visible.result.topicNormalized}
          onJumpToSource={jump}
          onVerifySource={verify}
        />
      ))}
      <Dialog open={!!preview} onOpenChange={(open) => { if (!open) setPreview(null); }}>
        <DialogContent>
          <DialogTitle>核对会议原句</DialogTitle>
          <DialogDescription>{preview?.title} · {preview?.speaker}</DialogDescription>
          <blockquote className="whitespace-pre-wrap break-words">{preview?.text}</blockquote>
        </DialogContent>
      </Dialog>
    </div>
  );
}
