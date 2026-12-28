import { useEffect, useMemo, useRef, useState } from 'react';
import { Button } from '../../components/ui';
import { actions, states } from './labels';
import { type Action, type DecisionMemory, type Labels, type Page,
  type Row, type Version, type View } from './contract';
import type { ReviewOutput } from '../ReviewResults';
import type { Source } from '../sources';
import { candidates, displayed, utf16, linked } from './evidence';

// Fixed in this build. No renderer preference, URL or IPC can lift the pause.
const pauseNewVersions = true;
const empty = { object_label: '', metric: '', scope: '' };
const fields = { object_label: '对象', metric: '指标', scope: '适用范围' };
const inputStyle = 'block w-full rounded-lg border border-hairline bg-surface px-3 py-2 text-ink-primary';
const unavailable = '当前资料或版本不可用，请刷新后重新核对。仅支持正常结束且来源可验证的正式会议。';

function Quote({ text, start, end }: { text: string; start: number; end: number }) {
  const range = utf16(text, start, end);
  if (!range) return <span>原证据不可用</span>;
  return <blockquote className="my-2 whitespace-pre-wrap rounded-lg bg-subtle p-3">
    {text.slice(0, range[0])}<mark>{text.slice(...range)}</mark>{text.slice(range[1])}
  </blockquote>;
}

export default function MemoryPanel({ bridge, result, inspect }: {
  bridge: DecisionMemory; result: ReviewOutput; inspect: (s: Source) => void;
}) {
  const { speeches, scope } = result.snapshot;
  const meetings = [scope.current, ...[...scope.prior].sort((a, b) => a.id < b.id ? -1 : 1)];
  const selection = { meeting_ids: meetings.map(m => m.id), topic: scope.topic };
  const choices = useMemo(() => pauseNewVersions ? [] : candidates(speeches, scope.topic, scope.current.id, result.decisions.timeline),
    [result, speeches, scope]);
  const [view, setView] = useState<View>('current');
  const [page, setPage] = useState<Page>();
  const [versions, setVersions] = useState<Version[]>([]);
  const [labels, setLabels] = useState<Labels>(empty);
  const [chosen, select] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, say] = useState('');
  const [unknown, setUnknown] = useState(false);
  const generation = useRef(0);
  const session = useRef<string>();
  const pending = useRef(false);
  const choice = chosen ? choices[Number(chosen)] : undefined;
  const previous = versions.at(-1);
  const related = choice && previous && linked(speeches, scope.topic, choice.source, previous, result.decisions.timeline)
    ? previous.decision_id : undefined;
  const key = () => ({ page_generation: session.current! });

  function invalidate() {
    generation.current++;
    if (session.current) void bridge.cancel(key()).catch(() => {});
    session.current = undefined;
  }
  function clear() {
    invalidate();
    setPage(undefined);
    setVersions([]);
    setUnknown(false);
    pending.current = false;
    setBusy(false);
  }
  function edit() {
    clear();
    say('');
  }
  async function request(task: (live: () => boolean) => Promise<void>) {
    if (pending.current) return;
    const id = ++generation.current;
    const live = () => generation.current === id;
    pending.current = true;
    setBusy(true);
    say('');
    try { await task(live); }
    catch {
      if (live()) { clear(); say(unavailable); }
    } finally {
      if (live()) { pending.current = false; setBusy(false); }
    }
  }
  async function read(mode: View, live: () => boolean, next = false) {
    const fresh = await bridge.list(next ? { ...key(), next: true } : { selection, view: mode });
    if (!live()) {
      void bridge.cancel({ page_generation: fresh.page_generation }).catch(() => {});
      return;
    }
    session.current = fresh.page_generation;
    setPage(next && page ? { ...fresh, items: [...page.items, ...fresh.items] } : fresh);
    setVersions([]);
  }
  function query(mode: View) {
    clear();
    setView(mode);
    void request(live => read(mode, live));
  }
  useEffect(() => {
    const onFocus = () => {
      if (session.current && !pending.current && !unknown) query(view);
    };
    const onHide = () => {
      if (document.hidden) { clear(); select(''); setLabels(empty); }
    };
    const stop = window.copilotBridge?.onBackendStatusChange?.(status => {
      if (!status.backendReady) { clear(); select(''); setLabels(empty); say(unavailable); }
    });
    window.addEventListener('focus', onFocus);
    document.addEventListener('visibilitychange', onHide);
    return () => {
      stop?.();
      window.removeEventListener('focus', onFocus);
      document.removeEventListener('visibilitychange', onHide);
    };
  });
  useEffect(() => () => invalidate(), []);

  function inspectVersion(row: Row, version?: Version) {
    void request(async live => {
      const detail = await bridge.detail({ ...key(), decision_id: row.decision_id });
      if (!live()) return;
      setVersions(detail);
      if (version) {
        const evidence = detail.find(v => v.revision === version.revision)?.evidence;
        const speech = speeches.find(s => s.meetingId === evidence?.meeting_id && s.utteranceId === evidence.utterance_id);
        if (speech && evidence?.valid && evidence.text === speech.text) inspect(speech);
        else throw Error();
      }
    });
  }

  function change(action: Action, row?: Row) {
    if (pauseNewVersions && action !== 'revoke' && action !== 'forget') return;
    void request(async live => {
      const source = action !== 'revoke' && action !== 'forget' ? choice?.source : undefined;
      if (!session.current) await read(view, live);
      if (!live()) return;
      let snapshot = '';
      if (source) {
        const bytes = new TextEncoder().encode(displayed(meetings, speeches));
        const digest = await crypto.subtle.digest('SHA-256', bytes);
        if (!live()) return;
        snapshot = Array.from(new Uint8Array(digest), n => n.toString(16).padStart(2, '0')).join('');
      }
      const status = await bridge.requestChange({
        ...key(), action, ...(source && { source, snapshot, offsets: meetings.map(m => m.offset) }),
        ...(row ? { target: { decision_id: row.decision_id, revision: row.revision,
          state: row.state === 'archived' ? 'superseded' : row.state, epoch: page!.epoch } } :
          { labels: { object_label: labels.object_label.trim(), metric: labels.metric.trim(), scope: labels.scope.trim() } }),
      });
      if (!live()) return;
      if (status === 'unknown') {
        setPage(undefined);
        setVersions([]);
        setUnknown(action !== 'forget');
        say('结果待核对，请重新查阅。不要重复提交。');
        return;
      }
      if (status === 'committed') { setLabels(empty); select(''); }
      query(view);
      say(status === 'committed' ? '已完成' + actions[action] + '。' : '已取消。');
    });
  }

  return <section aria-label="本机已确认" className="mb-6 space-y-3 rounded-xl border border-hairline p-4 text-[13px] leading-6 [overflow-wrap:anywhere]">
    <h3 className="text-sm font-semibold">本机已确认</h3>
    {pauseNewVersions && <p>已暂停新增确认、修订、重新确认和记录业务撤回。仍可查阅、撤销本人确认或删除整条记忆。
      历史确认仅反映当时的判断，当前是否仍有依据须重新核对原话。
      升级前结束的会议不会自动生成决定。查阅生效决定需要可验证的来源，旧会议请用“查阅全部历史”核对已有记录。</p>}
    <p className="text-ink-secondary">仅查询所选会议和关键词。本人确认不代表正式审批。记录留在本机，直至删除整条记忆或随来源清除，不自动导出。</p>
    <fieldset disabled={busy} className="min-w-0 space-y-3">
      {choices.length > 0 && <label className="block">选择主会中的完整决定或撤回原话
        <select className={inputStyle} value={chosen} onChange={e => { edit(); select(e.target.value); setLabels(empty); }}>
          <option value="">请选择原话</option>
          {choices.map((c, i) => <option key={i} value={i}>{c.speech.speaker} · {c.speech.startMs} 毫秒 · {c.detail}</option>)}
        </select>
      </label>}
      {choice && <Quote text={choice.speech.text} start={choice.source.start_cp} end={choice.source.end_cp} />}
      {choice && !choice.withdrawal && <div className="space-y-2">
        <div className="grid gap-2 sm:grid-cols-3">{(Object.keys(fields) as (keyof Labels)[]).map(k =>
          <label key={k}>{fields[k]}<input autoComplete="off" className={inputStyle} value={labels[k]} onChange={e => {
            edit(); setLabels({ ...labels, [k]: e.target.value });
          }} /></label>)}</div>
        <Button size="sm" disabled={Object.values(labels).some(v => !v.trim())} onClick={() => change('confirm')}>确认决定</Button>
      </div>}
      {choice && <p>要修改已有记录，请先查阅列表，点击对应记录的“查看版本与证据”。修订沿用原对象、指标和适用范围。</p>}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" onClick={() => query('current')}>查阅生效决定</Button>
        <Button size="sm" onClick={() => query('history')}>查阅全部历史</Button>
        {unknown && <Button size="sm" onClick={() => void request(async live => {
          const status = await bridge.checkResult(key());
          if (!live()) return;
          if (status === 'committed') { query(view); say('已查到提交回执，请核对当前状态。'); }
          else say('尚未查到回执，结果仍待核对。');
        })}>核对回执</Button>}
      </div>
      {page && !page.items.length && <p>所选会议与关键词下未找到相符记录。</p>}
      {page?.items.map(row => <article key={row.decision_id} className="space-y-2 border-t border-hairline pt-3">
        <h4 className="font-semibold">{row.labels.object_label} · {row.labels.metric} · {row.labels.scope}</h4>
        <p>{states[row.state]} · 第 {row.revision} 版 · 本人已确认于 {row.confirmed_at}</p>
        <div className="flex flex-wrap gap-2">
          <Button size="xs" onClick={() => inspectVersion(row)}>查看版本与证据</Button>
          {choice && related === row.decision_id && row.state === 'current' && (choice.withdrawal
            ? <Button size="xs" onClick={() => change('withdraw', row)}>记录业务撤回</Button>
            : <Button size="xs" onClick={() => change('revise', row)}>修订</Button>)}
          {choice && related === row.decision_id && !choice.withdrawal && row.state === 'stale' &&
            <Button size="xs" onClick={() => change('reconfirm', row)}>重新确认</Button>}
          {['current', 'stale', 'withdrawn'].includes(row.state) &&
            <Button size="xs" onClick={() => change('revoke', row)}>撤销本人确认</Button>}
          <Button size="xs" onClick={() => change('forget', row)}>删除整条记忆</Button>
        </div>
        {versions.filter(v => v.decision_id === row.decision_id).map(v => <div key={v.revision}>
          第 {v.revision} 版 · {states[v.state]} · {v.state_at} · {v.evidence.start_ms} 毫秒
          {v.evidence.valid && v.evidence.text ? <>
            <Quote text={v.evidence.text} start={v.evidence.start_cp} end={v.evidence.end_cp} />
            <Button size="xs" onClick={() => inspectVersion(row, v)}>回到原发言</Button>
          </> : <p>原证据已失效。</p>}
        </div>)}
      </article>)}
      {page?.more && <Button size="sm" onClick={() => void request(live => read(view, live, true))}>加载下一页</Button>}
    </fieldset>
    <p role="status">{busy ? '正在核对…' : message}</p>
    {busy && <Button size="sm" onClick={() => { clear(); say('已停止等待。如已发出提交，结果待核对。'); }}>停止等待</Button>}
  </section>;
}
