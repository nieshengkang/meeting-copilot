import { useEffect, useRef, useState, type FormEvent } from 'react';
import { ChevronDown, Loader2, Plus, X } from 'lucide-react';
import { Button } from '../components/ui';
import type { HistoryMeetingItem, KbDocumentSummary, KnowledgeBaseSummary } from '../types/contract';
import {
  eligibleDocument, eligibleMeeting, MAX_DOCUMENTS, MAX_MEETINGS, PAGE_SIZE,
  type MeetingChoice, type ReviewReader, type ReviewScope,
} from './sources';

interface PickerProps {
  api: ReviewReader;
  meetings: HistoryMeetingItem[];
  total: number;
  selectedId: string | null;
  onSelect?: (meeting?: MeetingChoice) => void;
  initial?: ReviewScope;
  loading: boolean;
  onStart: (scope: ReviewScope) => void;
  onCancel: () => void;
}

const field = 'h-10 min-w-0 w-full rounded-[10px] border border-hairline bg-surface px-3 text-[13px] text-ink-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 disabled:opacity-60';
const label = 'mb-1.5 block text-[13px] font-semibold text-ink-primary';

function meetingName(m: MeetingChoice) {
  return (m.title || '未命名会议') + ' · ' + new Date(m.started_at!).toLocaleString('zh-CN', {
    month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', year: 'numeric',
  });
}

function Choices<T extends { id: string }>({ selected, remove, format }: {
  selected: T[];
  remove: (id: string) => void;
  format: (value: T) => string;
}) {
  return (
    <div className="mt-1.5 flex flex-wrap gap-1.5">
      {selected.map(row => (
        <button
          key={row.id} type="button"
          aria-label={'移除' + format(row)} onClick={() => remove(row.id)}
          className="inline-flex max-w-full items-center gap-1 rounded-md bg-brand-soft px-2 py-1 text-xs text-brand hover:underline"
        >
          <span className="truncate">{format(row)}</span><X className="h-3 w-3 shrink-0" />
        </button>
      ))}
    </div>
  );
}

/** One deadline per user operation, including reads and any revalidation. */
export function reviewRequest(timeout: () => void) {
  const controller = new AbortController();
  const timer = setTimeout(() => {
    controller.abort();
    timeout();
  }, 30_000);
  return {
    signal: controller.signal,
    finish: () => clearTimeout(timer),
    abort: () => { clearTimeout(timer); controller.abort(); },
  };
}

export function SourcePicker({ api, meetings, total, selectedId, onSelect, initial, loading, onStart, onCancel }: PickerProps) {
  const [older, setOlder] = useState<MeetingChoice[]>(() =>
    initial ? [initial.current, ...initial.prior].filter(m => m.offset > 0) : []);
  const catalog = [...meetings.filter(eligibleMeeting).map(m => ({ ...m, offset: 0 })),
    ...older.filter(m => !meetings.some(row => row.id === m.id))];
  const [localId, setLocalId] = useState(initial?.current.id ?? selectedId ?? '');
  const currentId = onSelect ? selectedId : localId;
  const [prior, setPrior] = useState<MeetingChoice[]>(initial?.prior ?? []);
  const anchor = useRef(currentId);
  const pageRequest = useRef<ReturnType<typeof reviewRequest>>();
  const [offset, setOffset] = useState(PAGE_SIZE);
  const [moreBusy, setMoreBusy] = useState(false);
  const [moreError, setMoreError] = useState(false);
  const [topic, setTopic] = useState(initial?.topic ?? '');
  const [kbId, setKbId] = useState(initial?.documents[0]?.kb_id ?? '');
  const [libraries, setLibraries] = useState<KnowledgeBaseSummary[]>([]);
  const [documents, setDocuments] = useState<KbDocumentSummary[]>([]);
  const [chosen, setChosen] = useState<KbDocumentSummary[]>(initial?.documents ?? []);
  const [retry, setRetry] = useState(0);
  const [docState, setDocState] = useState<'busy' | 'ready' | 'error'>('busy');
  const current = catalog.find(m => m.id === currentId);
  const earlier = current
    ? catalog.filter(m => Date.parse(m.started_at!) < Date.parse(current.started_at!) &&
      !prior.some(p => p.id === m.id))
    : [];

  useEffect(() => {
    if (anchor.current !== currentId) {
      anchor.current = currentId;
      setPrior([]);
      setMoreBusy(false);
      setMoreError(false);
    }
    return () => pageRequest.current?.abort();
  }, [currentId]);

  useEffect(() => {
    const job = reviewRequest(() => setDocState('error'));
    const { signal } = job;
    setDocState('busy');
    setDocuments([]);
    void (async () => {
      const { items } = await api.listKnowledgeBases(signal);
      if (signal.aborted) return;
      const enabled = items.filter(kb => kb.enabled);
      setLibraries(enabled);
      if (kbId) {
        if (!enabled.some(kb => kb.id === kbId)) throw new Error();
        const docs = await api.listKbDocuments(kbId, signal);
        if (signal.aborted) return;
        setDocuments(docs.filter(doc => eligibleDocument(doc, kbId)));
      }
      setDocState('ready');
    })().catch(() => {
      if (!signal.aborted) setDocState('error');
    }).finally(job.finish);
    return job.abort;
  }, [api, kbId, retry, currentId]);

  async function loadMore() {
    pageRequest.current?.abort();
    const job = reviewRequest(() => { setMoreError(true); setMoreBusy(false); });
    pageRequest.current = job;
    setMoreBusy(true);
    setMoreError(false);
    try {
      const response = await api.listMeetings({ limit: PAGE_SIZE, offset }, job.signal);
      if (job.signal.aborted) return;
      setOlder(old => {
        const ids = new Set(catalog.map(m => m.id));
        return [...old, ...response.items.filter(m => eligibleMeeting(m) && !ids.has(m.id))
          .map(m => ({ ...m, offset }))];
      });
      setOffset(offset + PAGE_SIZE);
    } catch {
      if (!job.signal.aborted) setMoreError(true);
    } finally {
      job.finish();
      if (!job.signal.aborted) setMoreBusy(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!current || loading || (prior.length && !topic.trim()) || (kbId && !chosen.length)) return;
    onStart({ current, prior, topic: topic.trim(), documents: chosen });
  }

  return (
    <form onSubmit={submit} className="space-y-5">
      <fieldset disabled={loading} className="ling-review-form">
        <div>
          <div className="mb-1.5 flex items-center justify-between gap-2">
            <label className="text-[13px] font-semibold text-ink-primary" htmlFor="review-anchor">评审会议</label>
            {offset < total && (
              <button type="button" disabled={moreBusy} onClick={() => void loadMore()}
                className="inline-flex items-center gap-1 text-xs text-brand hover:underline">
                <ChevronDown className="h-3 w-3" />{moreBusy ? '读取中…' : '加载更早的会议'}
              </button>
            )}
          </div>
          <select id="review-anchor" className={field} value={current?.id ?? ''}
            onChange={e => {
              const id = e.currentTarget.value;
              if (onSelect) onSelect(catalog.find(m => m.id === id));
              else setLocalId(id);
            }}>
            <option value="">选择一场已结束、有转写的实时会议</option>
            {catalog.map(m => <option key={m.id} value={m.id}>{meetingName(m)}</option>)}
          </select>
          {!catalog.length && <p className="mt-2 text-xs text-ink-muted">未找到可用会议。回放、模拟会议及进行中的会议不参与分析。</p>}
          {moreError && <p role="alert" className="mt-1 text-xs text-status-danger">未能加载更早的会议，请重试。</p>}
        </div>
        <div>
          <label htmlFor="review-topic" className={label}>需求关键词{prior.length ? ' · 跨会追踪必填' : ' · 选填'}</label>
          <input id="review-topic" className={field} placeholder="例如退款期限，留空评审整场" value={topic}
            maxLength={60} onChange={e => setTopic(e.target.value)} required={!!prior.length} />
          <p className="mt-1 text-xs text-ink-muted">空格分隔多个关键词，需在同一条表述中全部出现。英文按完整标识符匹配。</p>
        </div>
        <div>
          <label htmlFor="review-prior" className={label}>关联早期会议 · 仅用于决策追踪和会前准备</label>
          <select id="review-prior" className={field} value="" disabled={!earlier.length || prior.length >= MAX_MEETINGS - 1}
            onChange={e => {
              const found = earlier.find(m => m.id === e.currentTarget.value);
              if (found) setPrior([...prior, found]);
            }}>
            <option value="">{earlier.length ? '按需加入早期会议，最多 7 场' : '没有其他可选的早期会议'}</option>
            {earlier.map(m => <option value={m.id} key={m.id}>{meetingName(m)}</option>)}
          </select>
          <Choices selected={prior} format={meetingName} remove={id => setPrior(prior.filter(p => p.id !== id))} />
        </div>
        <div>
          <label htmlFor="review-library" className={label}>对照文档 · 选填</label>
          <div className="grid min-w-0 gap-2 xl:grid-cols-2">
            <select id="review-library" value={kbId} className={field}
              onChange={e => { setKbId(e.target.value); setDocuments([]); setChosen([]); }}>
              <option value="">仅分析会议，不引入历史文档</option>
              {libraries.map(k => <option value={k.id} key={k.id}>{k.name}</option>)}
            </select>
            {kbId && (
              <select value="" className={field} aria-label="选择对照文档"
                disabled={docState !== 'ready' || chosen.length >= MAX_DOCUMENTS} onChange={e => {
                  const found = documents.find(d => d.id === e.currentTarget.value);
                  if (found) setChosen([...chosen, found]);
                }}>
                <option value="">{docState === 'busy' ? '读取中…' : documents.length ? '选择文档与版本，最多 3 份' : '暂无可用文档'}</option>
                {documents.filter(d => !chosen.some(c => c.id === d.id)).map(d =>
                  <option value={d.id} key={d.id}>{d.filename} · {d.version || '无版本号'}</option>)}
              </select>
            )}
          </div>
          <Choices selected={chosen} format={d => d.filename + ' · ' + (d.version || '无版本号')}
            remove={id => setChosen(chosen.filter(d => d.id !== id))} />
          {docState === 'error' && (
            <div role="alert" className="mt-1 flex items-center gap-2 text-xs text-ink-secondary">
              读取知识库失败
              <button type="button" className="text-brand underline" onClick={() => setRetry(retry + 1)}>重试</button>
            </div>
          )}
        </div>
      </fieldset>
      <div className="flex flex-wrap items-center gap-3 border-t border-hairline pt-4">
        <Button type="submit" variant="primary" disabled={loading || !current || (!!prior.length && !topic.trim()) ||
          (!!kbId && (!chosen.length || docState !== 'ready'))}>
          {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
          {loading ? '正在本地分析…' : '生成评审草稿'}
        </Button>
        {loading && <Button onClick={onCancel}>取消</Button>}
        <span className="text-xs text-ink-muted">{current ? prior.length + 1 : 0} 场会议 · {chosen.length} 份文档</span>
      </div>
    </form>
  );
}
