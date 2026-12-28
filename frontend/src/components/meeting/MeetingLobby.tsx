import { useEffect, useState } from 'react';
import {
  AudioLines, BookOpen, ChevronRight, CircleCheck, Headphones, KeyRound, Layers3, NotebookPen, X,
} from 'lucide-react';
import { useConnectionStore } from '../../stores/connectionStore';
import { formatDurationMs } from '../../stores/meetingStore';
import type { HistoryMeetingItem } from '../../types/contract';
import { Ling } from '../Ling';
import { isW28BuildEnabled } from '../../agent/registry';
import { useWatchStore } from '../../agent/watchStore';

type RecentState =
  | { phase: 'loading' }
  | { phase: 'error' }
  | { phase: 'ready'; rows: HistoryMeetingItem[] };

function meetingDate(value: string | null) {
  const date = value && new Date(value);
  if (!date || !Number.isFinite(date.getTime())) return '时间未记录';
  return date.toLocaleString('zh-CN', {
    year: 'numeric', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit',
  });
}

export function RecentMeetings({ onOpen, onBrowse }: {
  onOpen: (id: string) => void;
  onBrowse?: () => void;
}) {
  const client = useConnectionStore((s) => s.apiClient);
  const [state, setState] = useState<RecentState>({ phase: 'loading' });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!client?.listMeetings) {
      setState({ phase: 'error' });
      return;
    }
    const controller = new AbortController();
    const { signal } = controller;
    setState({ phase: 'loading' });
    void (async () => {
      try {
        const { items } = await client.listMeetings({ limit: 4, offset: 0 }, signal);
        if (!signal.aborted) setState({ phase: 'ready', rows: items });
      } catch {
        if (!signal.aborted) setState({ phase: 'error' });
      }
    })();
    return () => controller.abort();
  }, [client, attempt]);

  return (
    <section aria-label="最近会议" className="ling-desk-panel">
      <header>
        <h2>最近会议</h2>
        {onBrowse && (
          <button type="button" className="ling-desk-link" onClick={onBrowse}>
            查看全部 <ChevronRight size={15} />
          </button>
        )}
      </header>
      {state.phase === 'loading' ? (
        <div className="ling-recent-empty" role="status">正在读取本地会议…</div>
      ) : state.phase === 'error' ? (
        <div className="ling-recent-empty" role="status">
          <Ling pose="listen" size={88} />
          暂时无法读取最近会议
          {client && <button type="button" className="ling-desk-link" onClick={() => setAttempt(attempt + 1)}>重新加载</button>}
        </div>
      ) : state.rows.length === 0 ? (
        <div className="ling-recent-empty">
          <Ling pose="note" size={110} />
          <strong className="text-ink-primary">还没有会议记录</strong>
          <p>结束第一场会议后，在这里回顾转写和纪要。</p>
        </div>
      ) : state.rows.map((row) => {
        const Icon = row.source_mode === 'live' ? AudioLines : row.has_summary ? NotebookPen : Layers3;
        return (
          <button
            type="button" key={row.id} className="ling-recent-row"
            onClick={() => onOpen(row.id)}
          >
            <span className="ling-desk-glyph"><Icon size={19} /></span>
            <span className="min-w-0 flex-1">
              <strong className="block truncate" title={row.title}>{row.title || '未命名会议'}</strong>
              <small>{meetingDate(row.started_at)}　·　{formatDurationMs(row.duration_s * 1000)}</small>
            </span>
            <span className="ling-recent-kind">
              {row.source_mode === 'mock' ? '模拟会议' : row.source_mode === 'replay' ? '模拟回放' : row.has_summary ? '已有纪要' : '转写记录'}
            </span>
            <ChevronRight size={16} className="text-ink-muted" />
          </button>
        );
      })}
    </section>
  );
}

export function ReadinessPanel(props: {
  modelReady: boolean;
  modelLabel: string;
  docsReady: boolean;
  hasSelection: boolean;
  loopbackReady: boolean;
  output: string;
  onSettings?: () => void;
  onCheckAudio?: () => void;
  onKnowledge?: () => void;
  onDismiss: () => void;
  onReplay?: () => void;
}) {
  const rows = [
    { label: '模型服务', Icon: KeyRound, ready: props.modelReady, action: '去配置', onClick: props.onSettings,
      id: 'readiness-go-settings-btn', description: props.modelReady ? `${props.modelLabel}，请检查密钥与连接` : props.modelLabel },
    { label: '项目文档', Icon: BookOpen, ready: props.docsReady, action: '去导入', onClick: props.onKnowledge,
      id: 'readiness-go-kb-btn', description: props.docsReady
        ? (props.hasSelection ? '仅检索所选知识库' : '检索全部已启用知识库')
        : '可选，未导入亦可正常开会' },
    { label: '系统回采', Icon: Headphones, ready: props.loopbackReady, action: '去检测', onClick: props.onCheckAudio ?? props.onSettings,
      id: 'readiness-check-output-btn', description: props.loopbackReady ? `检测到 ${props.output}` : props.output },
  ];
  const count = rows.filter((r) => r.ready).length;
  return (
    <section
      data-testid="meeting-readiness-checklist"
      aria-label="开会前准备清单" className="ling-desk-panel"
    >
      <header>
        <h2 className="mr-auto">会前准备</h2>
        <span className="ling-recent-kind">已完成 {count} / 3</span>
        <button type="button" data-testid="meeting-readiness-dismiss-btn" aria-label="收起准备清单"
            className="rounded-md p-1 text-ink-muted hover:bg-subtle" onClick={props.onDismiss}>
          <X size={15} />
        </button>
      </header>
      <div className="h-1.5 overflow-hidden rounded-full bg-brand-soft">
        <div className="h-full rounded-full bg-gradient-to-r from-brand to-sky-400" style={{ width: `${count * 100 / 3}%` }} />
      </div>
      {rows.map(({ label, Icon, ready, action, onClick, id, description }) => (
        <button key={label} type="button" onClick={onClick} disabled={!onClick}
          data-testid={id} className="ling-recent-row">
          <span className="ling-desk-glyph"><Icon size={19} /></span>
          <span className="min-w-0 flex-1">
            <strong>{label}</strong>
            <small className="truncate" title={description}>{description}</small>
          </span>
          {ready ? <CircleCheck size={19} aria-label="已完成" className="text-status-success" /> :
            <span className="ling-desk-link">{action}<ChevronRight size={14} /></span>}
        </button>
      ))}
      {isW28BuildEnabled() && <ArmedWatchBanner />}
      {props.onReplay && (
        <button type="button" data-testid="readiness-try-demo-btn" onClick={props.onReplay} className="ling-desk-link">
          试听模拟会议（DEV）
        </button>
      )}
    </section>
  );
}

function ArmedWatchBanner() {
  const armed = useWatchStore((s) => s.armed);
  const abortArmed = useWatchStore((s) => s.abortArmed);
  const [expanded, setExpanded] = useState(false);
  if (!armed || armed.topics.length === 0) return null;
  return (
    <div
      data-testid="w28-armed-banner"
      className="mt-2 space-y-1.5 rounded-lg border border-brand/25 bg-brand-soft/60 px-3 py-2 text-xs text-ink-primary"
    >
      <div className="flex items-center justify-between gap-2">
        <span>
          已准备 {armed.topics.length} 项关注议题（{armed.includeSelf ? '含我的定稿' : '仅他人发言'}）
        </span>
        <div className="flex items-center gap-2">
          <button
            type="button"
            className="text-ink-secondary hover:text-ink-primary hover:underline"
            aria-expanded={expanded}
            onClick={() => setExpanded((prev) => !prev)}
          >
            {expanded ? '收起' : '查看'}
          </button>
          <button
            type="button"
            className="text-brand hover:underline"
            onClick={() => abortArmed('已取消待带入议题')}
          >
            取消带入
          </button>
        </div>
      </div>
      {expanded && (
        <ul className="space-y-1 border-t border-brand/15 pt-1.5 text-[11px] text-ink-secondary">
          {armed.topics.map((topic) => (
            <li key={topic.topicId} className="truncate" title={topic.question}>
              • {topic.question}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
