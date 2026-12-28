import { lazy, Suspense, useState } from 'react';
import { BookOpen, Check, ChevronRight, Clipboard, FileText, ListChecks, MessagesSquare, Milestone, ScanSearch } from 'lucide-react';
import { Badge, Button, cn } from '../components/ui';
import { grantedMemory, memoryBuild } from './availability';
import type { DecisionEvent } from './decisions';
import type { AcceptanceDraft, Finding } from './model';
import type { Report } from './report';
import type { ReviewSnapshot, Source } from './sources';

const MemoryPanel = memoryBuild ? lazy(() => import('./memory/MemoryPanel')) : null;

export interface ReviewOutput extends Report {
  snapshot: ReviewSnapshot;
  sources: Map<string, Source>;
}

type Inspect = (source: Source) => void;

const eventKind = { proposed: '提议', decided: '决定', changed: '调整', withdrawn: '撤回', pending: '待确认', resolved: '答复' };
const eventState = { current: '当前记录', superseded: '已被替代', withdrawn: '已撤回', uncertain: '待核对', closed: '已回应' };
const caseKind = { positive: '正向', boundary: '边界', negative: '反向', exception: '异常' };
const levels = { attention: '重点核对', review: '待核对', info: '线索' };

function timestamp(ms: number) {
  const seconds = Math.floor(ms / 1000);
  return Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0');
}

export function sourceLabel(s: Source) {
  if ('chunkId' in s) {
    return [s.filename, s.version, s.heading].filter(Boolean).join(' · ');
  }
  return [s.meetingTitle, new Date(s.startedAt).toLocaleDateString('zh-CN'), s.speaker, timestamp(s.startMs)]
    .filter(Boolean).join(' · ');
}

function EvidenceLinks({ ids, sources, inspect }: {
  ids: string[]; sources: Map<string, Source>; inspect: Inspect;
}) {
  return (
    <div className="ling-source-links mt-3 flex flex-wrap gap-1.5">
      {ids.map(id => {
        const item = sources.get(id)!;
        const Icon = 'chunkId' in item ? FileText : MessagesSquare;
        return (
          <button type="button" key={id} title={sourceLabel(item)}
            onClick={() => inspect(item)}
            className="inline-flex min-w-0 max-w-full items-center gap-1 rounded-lg border border-hairline bg-surface px-2 py-1 text-left text-xs text-brand hover:bg-brand-soft">
            <Icon className="h-3 w-3 shrink-0" /><span className="truncate">{sourceLabel(item)}</span>
            <ChevronRight className="h-3 w-3 shrink-0" />
          </button>
        );
      })}
    </div>
  );
}

function Draft({ value, onCopy }: { value: AcceptanceDraft; onCopy: (draft: AcceptanceDraft) => Promise<boolean> }) {
  const [state, setState] = useState<'idle' | 'checking' | 'done' | 'error'>('idle');
  return (
    <>
      <div className="flex items-start gap-2">
        <Badge variant="brand" className="shrink-0">{caseKind[value.kind]}</Badge>
        <h4 className="min-w-0 flex-1 font-semibold">{value.title}</h4>
        <Button size="xs" variant="ghost" disabled={state === 'checking'} onClick={async () => {
          setState('checking');
          setState(await onCopy(value) ? 'done' : 'error');
        }}>
          {state === 'done' ? <Check className="h-3 w-3" /> : <Clipboard className="h-3 w-3" />}
          {state === 'done' ? '已复制' : state === 'checking' ? '核对中…' : '复制草稿'}
        </Button>
      </div>
      <dl className="mt-3 grid grid-cols-[2.5rem_minmax(0,1fr)] gap-y-1 rounded-xl bg-subtle p-3 text-ink-secondary">
        <dt>前提</dt><dd>{value.given}</dd>
        <dt>操作</dt><dd>{value.when}</dd>
        <dt>预期</dt><dd>{value.then}</dd>
      </dl>
      {!!value.missing?.length && <p className="mt-2 text-ink-muted">缺少{value.missing.join('、')}，仅供检查。</p>}
      {state === 'error' && <p role="alert" className="mt-1 text-xs text-status-danger">未能复制，请检查剪贴板权限。</p>}
    </>
  );
}

function Note({ value }: { value: Finding | DecisionEvent }) {
  const event = 'atId' in value ? value : null;
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant={value.level === 'attention' ? 'warning' : value.level === 'review' ? 'brand' : 'default'}>
          {event?.kind === 'pending' && event.questionOnly ? '问句' : event ? eventKind[event.kind] : levels[value.level]}
        </Badge>
        <h4 className="font-semibold">{value.title}</h4>
        {event && <span className="ml-auto text-xs text-ink-muted">{eventState[event.state]}</span>}
      </div>
      <p className="mt-2 whitespace-pre-wrap text-ink-secondary">{value.detail}</p>
      {event?.caution && <p className="text-ink-secondary">{event.caution}</p>}
      {(value.before || value.after) && (
        <div className={cn('mt-3 grid gap-2', value.before && value.after && 'xl:grid-cols-2')}>
          {value.before && <div className="whitespace-pre-wrap rounded-lg bg-subtle p-3">
            <div className="mb-1 text-xs font-medium text-ink-muted">对照原文</div>{value.before}
          </div>}
          {value.after && <div className="whitespace-pre-wrap rounded-lg bg-brand-soft p-3">
            <div className="mb-1 text-xs font-medium text-brand dark:text-brand-hover">本次表述</div>{value.after}
          </div>}
        </div>
      )}
    </>
  );
}

type Entry = Finding | DecisionEvent | AcceptanceDraft;

type Verify = () => Promise<boolean>;
function Leads({ rows, result, inspect, verifyLeads }: {
  rows: Finding[]; result: ReviewOutput; inspect: Inspect; verifyLeads?: Verify;
}) {
  const [open,setOpen] = useState(false);
  const [busy,setBusy] = useState(false);
  async function toggle() {
    if (open) { setOpen(false); return; }
    if (!verifyLeads || busy) return;
    setBusy(true);
    try { setOpen(await verifyLeads()); } finally { setBusy(false); }
  }
  return <div className="mt-3 rounded-lg bg-subtle p-3">
    <button type="button" aria-expanded={open} disabled={busy || !verifyLeads} onClick={toggle}
      className="flex items-center gap-1 font-medium text-ink-primary">
      <ChevronRight className={cn('h-4 w-4',open && 'rotate-90')} aria-hidden />
      可能相关，需核对 · {rows.length}
    </button>
    <p className="text-xs text-ink-secondary">仅部分用词重合，不能作为直接依据。</p>
    {open && rows.map((item,i)=><div key={i} className="mt-3 border-t border-hairline pt-3">
      <p className="whitespace-pre-wrap">{item.detail}</p>
      <EvidenceLinks ids={item.sourceIds} sources={result.sources} inspect={inspect}/>
    </div>)}
  </div>;
}

function Section({ title, rows, empty, result, inspect, copy, verifyLeads }: {
  verifyLeads?: Verify;
  title: string; rows: Entry[]; empty: string; result: ReviewOutput; inspect: Inspect;
  copy: (draft: AcceptanceDraft) => Promise<boolean>;
}) {
  const [limit, setLimit] = useState(10);
  const collapsible = title === '其他问句' || title === '疑似答复';
  const [open,setOpen] = useState(!collapsible);
  return (
    <section aria-label={title}>
      <h3 className="ling-finding-title mb-2 flex items-center gap-2 text-[16px] font-semibold">
        {collapsible ? <button className="flex items-center gap-1 py-1" aria-expanded={open}
          type="button" onClick={()=>setOpen(!open)}>
          <ChevronRight className={cn('h-4 w-4',open && 'rotate-90')} aria-hidden/>
          {title} · {rows.length}
        </button> : <>{title}<span className="text-xs font-normal tabular-nums text-ink-muted">{rows.length}</span></>}
      </h3>
      {open && <>
      {!rows.length && <p className="text-xs leading-5 text-ink-muted">{empty}</p>}
      <div className="space-y-2">
        {rows.slice(0, limit).map((value, idx) => (
          <article key={idx} data-entry={'state' in value ? 'decision' : 'finding'} className="ling-finding text-sm leading-6 [overflow-wrap:anywhere]">
            {'given' in value ? <Draft value={value} onCopy={copy} /> : <Note value={value} />}
            <EvidenceLinks ids={value.sourceIds} sources={result.sources} inspect={inspect} />
            {'weak' in value && !!value.weak?.length &&
              <Leads rows={value.weak} result={result} inspect={inspect} verifyLeads={verifyLeads}/>}
          </article>
        ))}
      </div>
      {rows.length > limit && <Button className="mt-2" size="sm" onClick={() => setLimit(limit + 20)}>
        继续显示 · 还剩 {rows.length - limit} 条
      </Button>}
      </>}
    </section>
  );
}

const views = [
  { title: '需求对照', icon: ScanSearch },
  { title: '决策追踪', icon: Milestone },
  { title: '研发与测试', icon: ListChecks },
  { title: '会前准备', icon: BookOpen },
];

export function ReviewResults({ result, inspect, copy, verifyLeads }: {
  verifyLeads?: Verify;
  result: ReviewOutput; inspect: Inspect; copy: (draft: AcceptanceDraft) => Promise<boolean>;
}) {
  const [view, setView] = useState(0);
  const memory = grantedMemory();
  const { review, decisions, snapshot } = result;
  const topic = snapshot.scope.topic;
  const pending = decisions.open.filter(item => !item.questionOnly);
  const questions = decisions.open.filter(item => item.questionOnly && !item.possible);
  const sections: [string, Entry[], string][][] = [
    [
      ['需求变更', review.changes, '未找到可以对照的需求表述。可调整关键词或更换基准文档。'],
      ['业务规则缺口', review.gaps, '暂未识别出明确的规则缺口。'],
      ['风险与追问', review.risks, '没有匹配的风险提示，请结合原文复核。'],
    ],
    [
      ['未决问题', pending, '未找到明确标注为待确认或待解决的事项。'],
      ['疑似答复', decisions.possible, '暂无疑似答复。'],
      ['其他问句', questions, '没有其他需要核对答复的问句。'],
      ['决策时间线', decisions.timeline, '未找到带有明确决定、提议或撤回信号的原话。'],
      ['问题与答复', decisions.resolved, '尚未找到可对应的答复。'],
    ],
    [
      ['规则缺口', review.gaps, '暂未识别出明确的规则缺口。'],
      ['检查建议', [...review.cases.filter(c=>!c.testable), ...review.impacts], '没有匹配的检查建议。'],
      ['可判定用例', review.cases.filter(c=>c.testable), '暂无可判定用例。请补齐适用条件、操作输入和可观察的预期结果。'],
    ],
    [
      ['会前提纲', decisions.brief, '未找到可带入下次会议的决策或问题。'],
      ['需要带到下一次会议的问题', pending, '尚无明确标注的未决问题。'],
      ['疑似答复', decisions.possible, '暂无疑似答复。'],
      ['其他问句', questions, '没有其他需要核对答复的问句。'],
    ],
  ];
  return (
    <div>
      <p className="mb-3 break-words text-xs leading-5 text-ink-secondary">
        {snapshot.scope.current.title || '未命名会议'} · {topic ? '关键词「' + topic + '」' : '全场评审'} ·
        {' '}{snapshot.scope.prior.length + 1} 场会议 · {snapshot.scope.documents.length} 份对照文档
      </p>
      <nav aria-label="评审视图" className="ling-review-tabs">
        {views.map(({ title, icon: Icon }, idx) => (
          <button key={title} type="button" aria-pressed={view === idx} onClick={() => setView(idx)}
            className="inline-flex items-center justify-center gap-1.5 text-[13px] font-medium">
            <Icon className="h-3.5 w-3.5" />{title}
          </button>
        ))}
      </nav>
      <p className="mb-5 text-xs leading-5 text-ink-muted">
        <strong className="block">旧值、提纲和自动纪要须对照原文，暂不能据此定案。</strong>
        {view === 0 && (snapshot.scope.documents.length
          ? '只对照选中的文档。提示来自本地规则，点击出处核对原文。'
          : '未选对照文档。以下仅为本次会议中的提议，不能据此确认历史变更。')}
        {view === 1 && '按发言时间重建。未决问题有明确的待处理依据。疑似答复仅供核对，仍需查看双方原话。'}
        {view === 2 && '仅依据会议原话起草，未读取代码或接口依赖，也未执行用例。请由研发核实影响范围，补齐预期后再执行。'}
        {view === 3 && '仅回顾所选会议。提纲最多六项，优先核对分歧和明确未决的事项。'}
      </p>
      {view === 0 && snapshot.scope.documents.length > 0 && review.changes.length > 0 &&
        !review.changes.some(item => item.before) &&
        <p className="mb-4 rounded-lg bg-subtle p-3 text-sm" role="status">
          {review.changes.some(item => item.title === '对照候选过多')
            ? '部分表述对应的候选条款过多，请缩小资料范围后重新核对。'
            : review.changes.some(item=>item.level==='attention') ? '存在条款冲突，请核对版本与适用条件。'
            : '本次未匹配到可直接对照的文档条款。'}
          以下 {review.changes.length} 条均为会议线索，不能据此认定需求已变更。
        </p>}
      {view === 1 && MemoryPanel && !memory && (
        <p className="mb-4 text-xs leading-5 text-ink-secondary">
          本次未启用本机已确认记录。以下内容仅根据所选会议重建，不会自动保存为已确认决定。
        </p>
      )}
      {view === 1 && MemoryPanel && memory && <>
        <Suspense fallback={<p role="status">正在加载本机查阅工具…</p>}>
          <MemoryPanel bridge={memory} result={result} inspect={inspect} />
        </Suspense>
        <h3 className="mb-3 text-sm font-semibold">本次重建</h3>
      </>}
      <div className="space-y-6">
        {sections[view].map(([title, rows, empty]) => <Section
          key={view + title} title={title} rows={rows} empty={empty} result={result}
          inspect={inspect} copy={copy} verifyLeads={verifyLeads} />)}
      </div>
    </div>
  );
}
