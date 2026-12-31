import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { Loader2, RotateCcw, ScanSearch, ShieldCheck, SlidersHorizontal } from 'lucide-react';
import { Ling } from '../components/Ling';
import './review.css';
import { Button, Dialog, DialogContent, DialogDescription, DialogTitle } from '../components/ui';
import type { HistoryMeetingItem } from '../types/contract';
import type { AgentCapabilities } from '../agent/api';
import { isW28BuildEnabled, probeAgentCapabilities } from '../agent/registry';
import { grantedMemory } from './availability';
import type { AcceptanceDraft } from './model';
import { ReviewResults, sourceLabel, type ReviewOutput } from './ReviewResults';
import { reviewRequest, SourcePicker } from './SourcePicker';
import { runAnalysis } from './run';
import {
  checkSnapshot, eligibleMeeting, readSnapshot, ScopeError,
  type MeetingChoice, type ReviewReader, type ReviewScope, type Source,
} from './sources';

// Keep the candidate module graph out of regular history/review bundles.
// The runtime capability probe is still required before this can mount.
declare const __W28_AGENT_BUILD__: boolean | undefined;
const AgentPrepareWorkspace = typeof __W28_AGENT_BUILD__ !== 'undefined' && __W28_AGENT_BUILD__
  ? lazy(async () => ({ default: (await import('../agent/Workspace')).AgentPrepareWorkspace }))
  : null;

interface Props {
  api: ReviewReader;
  meetings: HistoryMeetingItem[];
  total: number;
  selectedId: string | null;
  onSelect?: (meeting?: MeetingChoice) => void;
  onJump: (meetingId: string, utteranceId: string, meta: HistoryMeetingItem) => void;
}

export default function ReviewWorkspace(props: Props) {
  // Only inputs of this draft own its lifetime. A late summary badge for an
  // unrelated meeting changes the list identity without changing our evidence.
  const [owner, setOwner] = useState({ api: props.api, meetings: [] as MeetingChoice[], generation: 0 });
  const changed = owner.meetings.some((selected, index) => {
    if (!index && props.onSelect && props.selectedId !== selected.id) return true;
    const row = props.meetings.find(m => m.id === selected.id);
    if (selected.offset > 0) return !!row || selected.offset >= props.total;
    return !row || !eligibleMeeting(row) || row.title !== selected.title ||
      row.started_at !== selected.started_at || row.ended_at !== selected.ended_at ||
      row.utterance_count !== selected.utterance_count;
  });
  if (props.api !== owner.api || changed) {
    setOwner({ api: props.api, meetings: [], generation: owner.generation + 1 });
    return null;
  }
  return <Workspace key={owner.generation} {...props}
    track={scope => setOwner({ ...owner, meetings: scope ? [scope.current, ...scope.prior] : [] })} />;
}

function Workspace({ api, meetings, selectedId, onSelect, total, onJump, track }: Props & {
  track: (scope?: ReviewScope) => void;
}) {
  const memory = grantedMemory();
  const pending = useRef<ReturnType<typeof reviewRequest>>();
  const [busy, setBusy] = useState(false);
  const [initial, setInitial] = useState<ReviewScope>();
  const [result, setResult] = useState<ReviewOutput>();
  const [error, setError] = useState('');
  const [preview, setPreview] = useState<Source | 'checking'>();
  const [pickerId, setPickerId] = useState(0);
  const agentTriggerRef = useRef<HTMLButtonElement | null>(null);
  const [agentCaps, setAgentCaps] = useState<AgentCapabilities | null>(null);
  const [agentOpen, setAgentOpen] = useState(false);
  useEffect(() => () => pending.current?.abort(), []);
  useEffect(() => {
    if (!AgentPrepareWorkspace || !isW28BuildEnabled()) return;
    const ac = new AbortController();
    void probeAgentCapabilities(api, ac.signal).then((res) => {
      if (ac.signal.aborted) return;
      if (res.available) {
        setAgentCaps(res.capabilities);
      } else {
        setAgentCaps(null);
        setAgentOpen(false);
      }
    });
    return () => ac.abort();
  }, [api]);
  useEffect(() => {
    // Switching selected meeting invalidates any open Wave 28 prepare shell immediately.
    setAgentOpen(false);
  }, [selectedId]);

  function nextRequest() {
    pending.current?.abort();
    pending.current = reviewRequest(() => {
      clear();
      setError('读取资料或分析超时，已取消本次操作。请缩小范围后重试。');
    });
    return pending.current;
  }
  function cancel() {
    pending.current?.abort();
    if (!result) track();
    setPreview(undefined);
    setBusy(false);
  }
  function clear(restore?: ReviewScope) {
    cancel();
    track(restore);
    setError('');
    setInitial(restore);
    setResult(undefined);
    setPickerId(n => n + 1);
  }
  function expire() {
    clear();
    setError('原资料已变更、已删除或暂时无法读取。已清除草稿，请刷新列表后重新选择。');
  }
  async function start(scope: ReviewScope) {
    const { signal, finish } = nextRequest();
    track(scope);
    setBusy(true);
    setError('');
    try {
      const snapshot = await readSnapshot(api, scope, signal);
      const report = await runAnalysis(snapshot, signal);
      await checkSnapshot(api, snapshot, signal);
      if (signal.aborted) return;
      const sources = new Map<string, Source>();
      for (const source of [...snapshot.speeches, ...snapshot.baseline]) sources.set(source.id, source);
      setResult({ ...report, snapshot, sources });
      setInitial(undefined);
    } catch (err) {
      if (!signal.aborted) {
        track();
        setError(err instanceof ScopeError
          ? err.message : '无法读取完整资料或完成本地分析，未保留部分结果。请刷新后重试。');
      }
    } finally {
      finish();
      if (!signal.aborted) setBusy(false);
    }
  }
  async function inspect(source: Source) {
    if (!result) return;
    const { signal, finish } = nextRequest();
    setPreview('checking');
    try {
      await checkSnapshot(api, result.snapshot, signal);
      if (!signal.aborted) setPreview(source);
    } catch {
      if (!signal.aborted) expire();
    } finally {
      finish();
    }
  }
  async function verifyLeads() {
    if (!result) return false;
    const { signal, finish } = nextRequest();
    try {
      await checkSnapshot(api, result.snapshot, signal);
      return !signal.aborted;
    } catch {
      if (!signal.aborted) expire();
      return false;
    } finally { finish(); }
  }
  async function copy(draft: AcceptanceDraft) {
    if (!result || !result.review.cases.includes(draft) || !navigator.clipboard?.writeText) return false;
    const { signal, finish } = nextRequest();
    const notes = draft.sourceIds.map(key => result.sources.get(key)!);
    if (!notes.length || !notes.every(s => s && 'utteranceId' in s &&
      s.meetingId === result.snapshot.scope.current.id)) { finish(); return false; }
    try {
      await checkSnapshot(api, result.snapshot, signal);
    } catch {
      if (!signal.aborted) expire();
      return false;
    } finally {
      finish();
    }
    if (signal.aborted) return false;
    try {
      await navigator.clipboard.writeText([
        '【验收草稿 · 待核对】' + draft.title, '前提　' + draft.given,
        '操作　' + draft.when, '预期　' + draft.then, ...notes.map(s => '出处　' + sourceLabel(s)),
      ].join('\n'));
      return true;
    } catch {
      return false;
    }
  }

  const previewMeeting = result && preview && preview !== 'checking' && 'utteranceId' in preview
    ? [result.snapshot.scope.current, ...result.snapshot.scope.prior].find(row => row.id === preview.meetingId)
    : undefined;

  return (
    <section aria-label="本地需求评审" className="ling-review">
        <header className="ling-review-header">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-xl font-bold">需求评审</h2>
              <span className="rounded-md bg-surface/80 px-2 py-1 text-xs font-medium text-brand">独立评审预览</span>
            </div>
            <span className="mt-2 flex items-center gap-1 text-xs text-ink-secondary">
              <ShieldCheck className="h-3.5 w-3.5" />本机分析 · 草稿仅在本页保留
            </span>
          </div>
          {!result && agentCaps && (
            <Button
              ref={agentTriggerRef}
              size="sm"
              variant={agentOpen ? 'secondary' : 'outline'}
              aria-expanded={agentOpen}
              onClick={() => setAgentOpen((prev) => !prev)}
            >
              本场关注准备
            </Button>
          )}
          {!result && memory && (
            <Button size="sm" disabled={busy} onClick={async () => {
              setBusy(true);
              try {
                const state = await memory.openCleanup();
                if (state === 'refresh') setError('请重新授权查阅，以核对清理结果。');
              } catch { setError('本机清理不可用，请稍后重新授权核对。'); }
              finally { setBusy(false); }
            }}>清理本机已确认记录</Button>
          )}
          {!result && <Ling pose="inspect" size={96} className="drop-shadow-md" />}
          {result && (
            <div className="flex items-center gap-1">
              <Button size="sm" onClick={() => clear(result.snapshot.scope)}>
                <SlidersHorizontal className="h-3.5 w-3.5" />调整资料
              </Button>
              <Button variant="ghost" size="sm" onClick={() => clear()}>
                <RotateCcw className="h-3.5 w-3.5" />清空
              </Button>
            </div>
          )}
        </header>
      <div className="ling-review-scroll">
        {error && <p role="alert" className="mb-4 rounded-lg bg-status-danger/10 p-3 text-xs text-status-danger">{error}</p>}
        {!result && agentOpen && agentCaps && AgentPrepareWorkspace && (
          <Suspense fallback={<p role="status">正在加载本场关注准备…</p>}>
            <AgentPrepareWorkspace
              capabilities={agentCaps}
              applicationApi={api}
              onJump={onJump}
              triggerRef={agentTriggerRef}
              onClose={() => setAgentOpen(false)}
            />
          </Suspense>
        )}
        {result ? (
          <ReviewResults result={result} inspect={inspect} copy={copy} verifyLeads={verifyLeads} />
        ) : (
          <>
            <p className="mb-5 flex gap-2 rounded-xl bg-subtle p-3 text-[13px] leading-6 text-ink-secondary">
              <ScanSearch size={16} className="mt-1 shrink-0 text-brand" aria-hidden="true" />
              对照需求变更、追踪决策，起草技术检查项和验收用例。只在本机读取所选会议双方的定稿发言和对照文档，不调用云模型，不改写纪要或待办。
            </p>
            <SourcePicker key={pickerId} api={api} meetings={meetings} total={total} selectedId={selectedId}
              onSelect={onSelect} initial={initial} loading={busy} onStart={start} onCancel={cancel} />
          </>
        )}
      </div>
      <Dialog open={!!preview} onOpenChange={open => { if (!open) cancel(); }}>
        <DialogContent className="max-w-[min(620px,92vw)]">
          <DialogTitle>核对原始出处</DialogTitle>
          <DialogDescription className="break-words">
            {preview && preview !== 'checking' ? sourceLabel(preview) : '正在核对原记录…'}
          </DialogDescription>
          {preview && preview !== 'checking' ? (
            <>
              <blockquote className="max-h-[50vh] overflow-y-auto whitespace-pre-wrap break-words rounded-xl border-l-2 border-brand bg-brand-soft p-4 text-sm leading-7">{preview.text}</blockquote>
              {'utteranceId' in preview && previewMeeting && (
                <Button className="justify-self-end"
                  onClick={() => onJump(preview.meetingId, preview.utteranceId, previewMeeting)}>
                  离开草稿并定位转写
                </Button>
              )}
            </>
          ) : <Loader2 className="h-5 w-5 animate-spin text-brand" />}
        </DialogContent>
      </Dialog>
    </section>
  );
}
