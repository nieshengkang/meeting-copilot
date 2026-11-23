import { useEffect, useRef, useState } from 'react';
import { ArrowDown, Check, Edit2, Loader2, Radio, X } from 'lucide-react';
import { formatDurationMs } from '../../stores/meetingStore';
import type {
  AsrChannelStatus,
  AudioChannel,
  KbTermItem,
  MeetingUtterance,
  WsTranscriptPartialPayload,
} from '../../types/contract';
import { HighlightedTermText } from './HighlightedTermText';

export interface TranscriptPanelProps {
  utterances: MeetingUtterance[];
  partialsByChannel: Partial<Record<AudioChannel, WsTranscriptPartialPayload>>;
  asrStatus: { loopback: AsrChannelStatus; mic: AsrChannelStatus };
  loadingHistory: boolean;
  renamingSpeakerId: string | null;
  canRenameSpeaker: boolean;
  onRenameSpeaker: (speakerId: string, newName: string) => Promise<void>;
  activeTerms?: readonly KbTermItem[];
}

const SCROLL_BOTTOM_THRESHOLD_PX = 40;

function fallbackSpeakerColor(channel: AudioChannel): string {
  return channel === 'mic' ? '#059669' : '#2563eb';
}

function asrBadgeStyle(status: AsrChannelStatus): string {
  if (status === 'connected') {
    return 'border-emerald-200 bg-emerald-50 text-emerald-700';
  }
  if (status === 'reconnecting' || status === 'connecting') {
    return 'border-amber-200 bg-amber-50 text-amber-700';
  }
  if (status === 'error') {
    return 'border-rose-200 bg-rose-50 text-rose-700';
  }
  return 'border-slate-200 bg-slate-100 text-slate-500';
}

export function TranscriptPanel({
  utterances,
  partialsByChannel,
  asrStatus,
  loadingHistory,
  renamingSpeakerId,
  canRenameSpeaker,
  onRenameSpeaker,
  activeTerms = [],
}: TranscriptPanelProps) {
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const [isUserScrolledUp, setIsUserScrolledUp] = useState(false);

  // Inline speaker rename draft keyed by utterance/partial click target
  const [editingKey, setEditingKey] = useState<string | null>(null);
  const [editingSpeakerId, setEditingSpeakerId] = useState<string | null>(null);
  const [draftSpeakerName, setDraftSpeakerName] = useState('');

  const activePartials = (['loopback', 'mic'] as const)
    .map((channel) => partialsByChannel[channel])
    .filter((item): item is WsTranscriptPartialPayload => Boolean(item && item.text.trim()));

  // Auto-scroll when new utterances or partials arrive unless user scrolled up
  useEffect(() => {
    const el = scrollRef.current;
    if (!el || isUserScrolledUp) {
      return;
    }
    el.scrollTop = el.scrollHeight;
  }, [utterances, partialsByChannel, isUserScrolledUp]);

  const handleScroll = () => {
    const el = scrollRef.current;
    if (!el) {
      return;
    }
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    setIsUserScrolledUp(distanceFromBottom > SCROLL_BOTTOM_THRESHOLD_PX);
  };

  const handleScrollToLatest = () => {
    const el = scrollRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
    setIsUserScrolledUp(false);
  };

  const startEditingSpeaker = (key: string, speakerId: string, currentName: string) => {
    if (!canRenameSpeaker) {
      return;
    }
    setEditingKey(key);
    setEditingSpeakerId(speakerId);
    setDraftSpeakerName(currentName);
  };

  const cancelEditingSpeaker = () => {
    setEditingKey(null);
    setEditingSpeakerId(null);
    setDraftSpeakerName('');
  };

  const submitSpeakerRename = async () => {
    if (!editingSpeakerId) {
      return;
    }
    const trimmed = draftSpeakerName.trim();
    if (!trimmed) {
      cancelEditingSpeaker();
      return;
    }
    try {
      await onRenameSpeaker(editingSpeakerId, trimmed);
      cancelEditingSpeaker();
    } catch {
      // Error surfaced via store banner
    }
  };

  return (
    <section
      className="relative flex min-h-0 flex-col rounded-xl border border-slate-200 bg-white shadow-sm"
      aria-label="实时转写面板"
    >
      {/* Panel Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-3">
        <div className="flex items-center gap-2">
          <Radio className="h-4 w-4 text-indigo-600" />
          <h2 className="text-sm font-bold text-slate-900">实时转写</h2>
          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
            {utterances.length} 条定稿
          </span>
        </div>

        <div className="flex items-center gap-1.5 text-[10px]">
          <span
            className={`rounded-full border px-2 py-0.5 font-medium ${asrBadgeStyle(asrStatus.loopback)}`}
            title={`他人通道 ASR 状态：${asrStatus.loopback}`}
          >
            他人:{asrStatus.loopback}
          </span>
          <span
            className={`rounded-full border px-2 py-0.5 font-medium ${asrBadgeStyle(asrStatus.mic)}`}
            title={`我通道 ASR 状态：${asrStatus.mic}`}
          >
            我:{asrStatus.mic}
          </span>
        </div>
      </div>

      {/* Scrollable Stream */}
      <div
        ref={scrollRef}
        onScroll={handleScroll}
        data-testid="transcript-scroll-container"
        className="flex-1 space-y-2.5 overflow-y-auto px-4 py-3"
      >
        {loadingHistory && utterances.length === 0 ? (
          <div className="flex items-center justify-center gap-2 py-12 text-xs text-slate-500">
            <Loader2 className="h-4 w-4 animate-spin text-indigo-600" />
            <span>正在恢复当前会议转写记录…</span>
          </div>
        ) : utterances.length === 0 && activePartials.length === 0 ? (
          <div className="flex h-full min-h-[220px] flex-col items-center justify-center rounded-lg border border-dashed border-slate-200 bg-slate-50/70 px-4 py-8 text-center">
            <p className="text-xs font-medium text-slate-600">暂无实时转写内容</p>
            <p className="mt-1 text-[11px] text-slate-400">
              点击上方「开始监听」或「模拟会议」导入 .wav / .json 即可看到双路实时转写流；点击说话人名称可快捷改名。
            </p>
          </div>
        ) : null}

        {/* Finalized utterances (black, fixed) */}
        {utterances.map((item) => {
          const color = item.speaker_color || fallbackSpeakerColor(item.channel);
          const isEditingThis = editingKey === item.utterance_id;
          const isSavingThis = renamingSpeakerId === item.speaker_id;

          return (
            <article
              key={item.utterance_id}
              data-testid={`utterance-${item.utterance_id}`}
              className="group rounded-lg border border-slate-100 bg-white px-3 py-2 text-sm leading-relaxed transition-colors hover:border-slate-200 hover:bg-slate-50/60"
            >
              <div className="flex flex-wrap items-center gap-1.5 text-xs">
                <span className="font-mono text-[11px] text-slate-400">
                  [{formatDurationMs(item.start_ms)}]
                </span>
                <span
                  className="inline-block h-2.5 w-2.5 shrink-0 rounded-full"
                  style={{ backgroundColor: color }}
                  aria-hidden="true"
                />

                {isEditingThis ? (
                  <span className="inline-flex items-center gap-1">
                    <input
                      type="text"
                      value={draftSpeakerName}
                      onChange={(e) => setDraftSpeakerName(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          void submitSpeakerRename();
                        } else if (e.key === 'Escape') {
                          cancelEditingSpeaker();
                        }
                      }}
                      data-testid="speaker-rename-input"
                      aria-label="修改说话人名称"
                      autoFocus
                      className="w-28 rounded border border-indigo-400 bg-white px-1.5 py-0.5 text-xs font-semibold text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-100"
                    />
                    <button
                      type="button"
                      disabled={isSavingThis}
                      onClick={() => void submitSpeakerRename()}
                      data-testid="speaker-rename-save"
                      className="rounded bg-indigo-600 p-1 text-white hover:bg-indigo-700 disabled:opacity-50"
                      aria-label="保存说话人名称"
                    >
                      {isSavingThis ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        <Check className="h-3 w-3" />
                      )}
                    </button>
                    <button
                      type="button"
                      onClick={cancelEditingSpeaker}
                      className="rounded border border-slate-200 bg-white p-1 text-slate-500 hover:bg-slate-100"
                      aria-label="取消修改说话人"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </span>
                ) : (
                  <button
                    type="button"
                    disabled={!canRenameSpeaker}
                    onClick={() =>
                      startEditingSpeaker(
                        item.utterance_id,
                        item.speaker_id,
                        item.speaker_name,
                      )
                    }
                    className="inline-flex items-center gap-1 rounded px-1 py-0.5 font-semibold transition-colors hover:bg-slate-100 disabled:cursor-default disabled:hover:bg-transparent"
                    style={{ color }}
                    title={canRenameSpeaker ? '点击修改说话人名称' : undefined}
                  >
                    <span>{item.speaker_name}：</span>
                    {canRenameSpeaker ? (
                      <Edit2 className="h-3 w-3 opacity-0 transition-opacity group-hover:opacity-70" />
                    ) : null}
                  </button>
                )}

                <span className="ml-auto rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-400">
                  {item.channel === 'mic' ? '我·麦' : '他人·声卡'}
                </span>
              </div>

              <p className="mt-1 whitespace-pre-wrap text-sm font-normal text-slate-900">
                <HighlightedTermText text={item.text} activeTerms={activeTerms} />
              </p>
            </article>
          );
        })}

        {/* Mutable partial results (gray italic) */}
        {activePartials.map((partial) => {
          const color = partial.speaker_color || fallbackSpeakerColor(partial.channel);
          return (
            <article
              key={`partial-${partial.channel}`}
              data-testid={`transcript-partial-${partial.channel}`}
              className="rounded-lg border border-dashed border-slate-200 bg-slate-50/80 px-3 py-2 text-sm leading-relaxed"
            >
              <div className="flex items-center gap-1.5 text-xs">
                <span className="font-mono text-[11px] text-slate-400">
                  [{formatDurationMs(partial.start_ms)}]
                </span>
                <span
                  className="inline-block h-2.5 w-2.5 shrink-0 rounded-full opacity-70"
                  style={{ backgroundColor: color }}
                  aria-hidden="true"
                />
                <span className="font-semibold opacity-75" style={{ color }}>
                  {partial.speaker_name}：
                </span>
                <span className="ml-auto rounded-full bg-indigo-50 px-2 py-0.5 text-[10px] font-medium text-indigo-600">
                  识别中…
                </span>
              </div>
              <p className="mt-1 whitespace-pre-wrap text-sm italic text-slate-400">
                {partial.text}
              </p>
            </article>
          );
        })}
      </div>

      {/* Floating "Scroll to latest" button when user manually scrolled up */}
      {isUserScrolledUp ? (
        <button
          type="button"
          data-testid="scroll-to-latest-btn"
          onClick={handleScrollToLatest}
          className="absolute bottom-4 right-4 inline-flex items-center gap-1.5 rounded-full bg-indigo-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-lg transition-transform hover:scale-105 hover:bg-indigo-700"
        >
          <ArrowDown className="h-3.5 w-3.5" />
          <span>回到最新</span>
        </button>
      ) : null}
    </section>
  );
}
