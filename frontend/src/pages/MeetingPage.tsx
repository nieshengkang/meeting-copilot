import { useEffect, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  FlaskConical,
  MessageSquare,
  Mic,
  MicOff,
  Pause,
  Play,
  RotateCcw,
  Send,
  Sparkles,
  Square,
  X,
} from 'lucide-react';
import { AudioLevelMeter } from '../components/meeting/AudioLevelMeter';
import { PrivacyConsentModal } from '../components/meeting/PrivacyConsentModal';
import { ReplayUploadModal } from '../components/meeting/ReplayUploadModal';
import { TranscriptPanel } from '../components/meeting/TranscriptPanel';
import { MockModeBadge } from '../components/MockModeBadge';
import { useConnectionStore } from '../stores/connectionStore';
import { formatDurationMs, useMeetingStore } from '../stores/meetingStore';
import { useSettingsStore } from '../stores/settingsStore';
import type { ControlAction, MeetingState, ReplayMeetingOptions } from '../types/contract';

const MEETING_STATE_META: Record<
  MeetingState,
  { label: string; dotClass: string; badgeClass: string }
> = {
  idle: {
    label: '待命中',
    dotClass: 'bg-slate-400',
    badgeClass: 'border-slate-200 bg-slate-100 text-slate-700',
  },
  listening: {
    label: '监听中',
    dotClass: 'bg-emerald-500 animate-pulse',
    badgeClass: 'border-emerald-200 bg-emerald-50 text-emerald-800',
  },
  paused: {
    label: '已暂停',
    dotClass: 'bg-amber-500',
    badgeClass: 'border-amber-200 bg-amber-50 text-amber-800',
  },
};

export function MeetingPage() {
  const apiClient = useConnectionStore((s) => s.apiClient);
  const wsState = useConnectionStore((s) => s.wsState);
  const lastWsError = useConnectionStore((s) => s.lastWsError);
  const sendControl = useConnectionStore((s) => s.sendControl);

  const asrProvider = useSettingsStore((s) => s.settings.asr.provider);

  const {
    meetingId,
    meetingTitle,
    meetingState,
    elapsedMs,
    lastStatusAtMs,
    sourceMode,
    isMock,
    micEnabled,
    silenceWarning,
    audioLevels,
    asrStatus,
    partialsByChannel,
    utterances,
    loadingHistory,
    renamingSpeakerId,
    privacyModalOpen,
    replaying,
    replayNotice,
    replayError,
    lastError,
    setMeetingTitle,
    clearError,
    clearReplayFeedback,
    hydrateCurrentMeeting,
    renameSpeaker,
    requestStartListening,
    confirmPrivacyConsent,
    cancelPrivacyConsent,
    toggleMic,
    startReplay,
  } = useMeetingStore();

  const [replayModalOpen, setReplayModalOpen] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [tickNowMs, setTickNowMs] = useState<number>(() => Date.now());

  const isConnected = wsState === 'connected';
  const stateMeta = MEETING_STATE_META[meetingState] ?? MEETING_STATE_META.idle;
  const showMockBadge = isMock || sourceMode === 'mock' || asrProvider === 'mock';

  // Restore active/latest meeting utterances when apiClient becomes ready
  useEffect(() => {
    if (!apiClient || meetingId || utterances.length > 0) {
      return;
    }
    void hydrateCurrentMeeting(apiClient);
  }, [apiClient, meetingId, utterances.length, hydrateCurrentMeeting]);

  // Smooth local 1s timer display while actively listening
  useEffect(() => {
    if (meetingState !== 'listening') {
      return;
    }
    setTickNowMs(Date.now());
    const timer = setInterval(() => {
      setTickNowMs(Date.now());
    }, 1000);
    return () => clearInterval(timer);
  }, [meetingState, elapsedMs, lastStatusAtMs]);

  const displayedElapsedMs =
    meetingState === 'listening' && lastStatusAtMs !== null
      ? elapsedMs + Math.max(0, tickNowMs - lastStatusAtMs)
      : elapsedMs;

  const handleStartClick = () => {
    setActionError(null);
    try {
      requestStartListening(sendControl, {
        meeting_title: meetingTitle.trim() || undefined,
        mic_enabled: micEnabled,
      });
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleConfirmPrivacy = () => {
    setActionError(null);
    try {
      confirmPrivacyConsent(sendControl);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleSimpleControl = (action: ControlAction) => {
    setActionError(null);
    try {
      sendControl(action);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleToggleMic = () => {
    setActionError(null);
    try {
      toggleMic(isConnected ? sendControl : null);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleRenameSpeaker = async (speakerId: string, newName: string) => {
    if (!apiClient) {
      return;
    }
    await renameSpeaker(apiClient, speakerId, newName);
  };

  const handleReplaySubmit = async (file: File, options: ReplayMeetingOptions) => {
    if (!apiClient) {
      throw new Error('本地后端尚未就绪，无法启动模拟回放');
    }
    await startReplay(apiClient, file, options);
  };

  const combinedError =
    actionError ??
    lastError ??
    (lastWsError ? `[${lastWsError.code}] ${lastWsError.message}` : null);

  return (
    <div className="flex h-full min-h-[600px] flex-col gap-3 p-4">
      {/* Top Control Bar (PRD §6) */}
      <header className="flex flex-wrap items-center gap-2.5 rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
        {/* Status Indicator + HH:MM:SS Timer */}
        <div
          className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-semibold ${stateMeta.badgeClass}`}
        >
          <span className={`h-2.5 w-2.5 rounded-full ${stateMeta.dotClass}`} />
          <span>{stateMeta.label}</span>
          <span data-testid="meeting-state-value" className="sr-only">
            {meetingState}
          </span>
          <span
            data-testid="meeting-timer"
            className="font-mono text-xs font-bold tracking-tight"
          >
            {formatDurationMs(displayedElapsedMs)}
          </span>
        </div>

        {/* Dual-Channel Live Audio Levels */}
        <AudioLevelMeter
          loopbackLevel={audioLevels.loopback}
          micLevel={audioLevels.mic}
          micEnabled={micEnabled}
        />

        {/* Meeting Title Input */}
        <div className="flex min-w-[180px] flex-1 items-center gap-1.5">
          <label htmlFor="meeting-title-input" className="shrink-0 text-xs font-semibold text-slate-600">
            主题:
          </label>
          <input
            id="meeting-title-input"
            type="text"
            value={meetingTitle}
            onChange={(e) => setMeetingTitle(e.target.value)}
            placeholder="输入会议主题（如：会员积分 V3 评审）"
            className="w-full min-w-[140px] rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
          />
        </div>

        {/* Quick Mic Toggle */}
        <button
          type="button"
          data-testid="toggle-mic-btn"
          onClick={handleToggleMic}
          title={micEnabled ? '点击关闭麦克风采集（只听不说）' : '点击开启麦克风采集'}
          className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition-colors ${
            micEnabled
              ? 'border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100'
              : 'border-slate-300 bg-slate-100 text-slate-600 hover:bg-slate-200'
          }`}
        >
          {micEnabled ? <Mic className="h-3.5 w-3.5" /> : <MicOff className="h-3.5 w-3.5" />}
          <span>{micEnabled ? '麦克风开' : '麦克风关'}</span>
        </button>

        {/* Meeting Lifecycle Controls: Start / Pause / Resume / Stop */}
        <div className="flex items-center gap-1.5">
          {meetingState === 'idle' ? (
            <button
              type="button"
              data-testid="start-listening-btn"
              disabled={!isConnected}
              onClick={handleStartClick}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-slate-300"
            >
              <Play className="h-3.5 w-3.5" />
              <span>开始监听</span>
            </button>
          ) : null}

          {meetingState === 'listening' ? (
            <button
              type="button"
              data-testid="pause-listening-btn"
              disabled={!isConnected}
              onClick={() => handleSimpleControl('pause')}
              className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-900 hover:bg-amber-100 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Pause className="h-3.5 w-3.5" />
              <span>暂停</span>
            </button>
          ) : null}

          {meetingState === 'paused' ? (
            <button
              type="button"
              data-testid="resume-listening-btn"
              disabled={!isConnected}
              onClick={() => handleSimpleControl('resume')}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-slate-300"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              <span>恢复</span>
            </button>
          ) : null}

          {meetingState !== 'idle' ? (
            <button
              type="button"
              data-testid="stop-listening-btn"
              disabled={!isConnected}
              onClick={() => handleSimpleControl('stop')}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-300 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-900 hover:bg-rose-100 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Square className="h-3.5 w-3.5" />
              <span>结束</span>
            </button>
          ) : null}
        </div>

        {/* Mock Replay Import Entry */}
        <button
          type="button"
          data-testid="open-replay-modal-btn"
          disabled={!apiClient || replaying}
          onClick={() => {
            clearReplayFeedback();
            setReplayModalOpen(true);
          }}
          className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-900 hover:bg-amber-100 disabled:cursor-not-allowed disabled:opacity-50"
          title="导入本地 .wav 音频或 .json 剧本模拟会议"
        >
          <FlaskConical className="h-3.5 w-3.5" />
          <span>模拟会议</span>
        </button>

        {/* Prominent Anti-Fake MockModeBadge */}
        {showMockBadge ? (
          <MockModeBadge
            compact
            label={
              sourceMode === 'replay'
                ? '模拟回放模式（非真实云端）'
                : '模拟模式（非真实云端）'
            }
          />
        ) : null}
      </header>

      {/* 60-Second Silence Warning Banner (PRD §5.1) */}
      {silenceWarning ? (
        <div
          data-testid="silence-warning-banner"
          role="alert"
          className="flex items-center gap-2.5 rounded-xl border border-amber-300 bg-amber-50 px-4 py-2.5 text-xs font-medium text-amber-950"
        >
          <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
          <span>未检测到声音，请确认腾讯会议的扬声器是否为当前设备</span>
        </div>
      ) : null}

      {/* Replay Notice Banner */}
      {replayNotice ? (
        <div
          data-testid="replay-notice-banner"
          className="flex items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2 text-xs font-medium text-emerald-900"
        >
          <div className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
            <span>{replayNotice}</span>
          </div>
          <button
            type="button"
            onClick={clearReplayFeedback}
            className="rounded p-0.5 text-emerald-700 hover:bg-emerald-100"
            aria-label="关闭模拟回放提示"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ) : null}

      {/* Error Banner */}
      {combinedError ? (
        <div
          data-testid="meeting-error-banner"
          role="alert"
          className="flex items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-medium text-rose-900"
        >
          <div className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0 text-rose-600" />
            <span>{combinedError}</span>
          </div>
          <button
            type="button"
            onClick={() => {
              setActionError(null);
              clearError();
            }}
            className="rounded p-0.5 text-rose-700 hover:bg-rose-100"
            aria-label="关闭错误提示"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ) : null}

      {/* PRD §6 Three-Column Desktop Layout */}
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 lg:grid-cols-12">
        {/* Left Column: Real-Time Transcript Stream */}
        <div className="flex min-h-[320px] flex-col lg:col-span-4">
          <TranscriptPanel
            utterances={utterances}
            partialsByChannel={partialsByChannel}
            asrStatus={asrStatus}
            loadingHistory={loadingHistory}
            renamingSpeakerId={renamingSpeakerId}
            canRenameSpeaker={Boolean(apiClient)}
            onRenameSpeaker={handleRenameSpeaker}
          />
        </div>

        {/* Middle Column: Plain-Language Explanation Card Stream (M4 Placeholder) */}
        <section
          aria-label="人话解释卡片流"
          data-testid="m4-explain-placeholder"
          className="flex min-h-[260px] flex-col rounded-xl border border-slate-200 bg-white shadow-sm lg:col-span-5"
        >
          <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
            <div className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-indigo-600" />
              <h2 className="text-sm font-bold text-slate-900">人话解释</h2>
            </div>
            <span className="rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-0.5 text-[10px] font-semibold text-indigo-700">
              M4 占位 · MVP 交付
            </span>
          </div>

          <div className="flex flex-1 flex-col justify-center gap-3 p-5">
            <div className="rounded-xl border border-dashed border-indigo-200 bg-indigo-50/40 p-4">
              <div className="text-xs font-bold text-indigo-950">
                M4 里程碑将在此流式呈现结构化「人话解释」卡片
              </div>
              <p className="mt-1 text-xs leading-relaxed text-slate-600">
                当语义分段器在停顿 ≥ 2.0s 或累计字数达标后切分发言，系统将结合左侧实时转写与知识库混合检索结果，输出固定四块大白话解读：
              </p>
              <ul className="mt-3 space-y-1.5 text-xs text-slate-700">
                <li className="rounded-md bg-white/90 px-2.5 py-1.5">
                  🗣 <strong>他在说什么</strong>：1~3 句大白话复述，术语附括号解释
                </li>
                <li className="rounded-md bg-white/90 px-2.5 py-1.5">
                  🧩 <strong>业务逻辑</strong>：条件、分支、边界与涉及角色/系统
                </li>
                <li className="rounded-md bg-white/90 px-2.5 py-1.5">
                  📚 <strong>和以往需求的关系</strong>：严格基于知识库出处，绝不编造
                </li>
                <li className="rounded-md bg-white/90 px-2.5 py-1.5">
                  ❓ <strong>你可以问</strong>：1~3 个可直接抛出的边界与异常问题
                </li>
              </ul>
            </div>
          </div>
        </section>

        {/* Right Column: PRD Citation / Follow-Up Drawer (M4 Placeholder) */}
        <section
          aria-label="原文与追问面板"
          data-testid="m4-ask-placeholder"
          className="flex min-h-[260px] flex-col rounded-xl border border-slate-200 bg-white shadow-sm lg:col-span-3"
        >
          <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
            <div className="flex items-center gap-2">
              <BookOpen className="h-4 w-4 text-indigo-600" />
              <h2 className="text-sm font-bold text-slate-900">原文 / 追问</h2>
            </div>
            <span className="rounded-full border border-slate-200 bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-600">
              M4 占位
            </span>
          </div>

          <div className="flex flex-1 flex-col justify-center gap-3 p-4 text-xs text-slate-600">
            <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50/80 p-3.5">
              <div className="font-semibold text-slate-800">📎 PRD 出处原文高亮</div>
              <p className="mt-1 leading-relaxed text-slate-500">
                M4 接入解释卡片出处链接后，点击引用徽标将在此展开历史 PRD 对应章节并高亮命中片段。
              </p>
            </div>
            <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50/80 p-3.5">
              <div className="font-semibold text-slate-800">💬 上下文追问对话</div>
              <p className="mt-1 leading-relaxed text-slate-500">
                M4 将支持选中转写/解释任意词句发起追问，结合会议滚动摘要与知识库片段流式回答。
              </p>
            </div>
          </div>
        </section>
      </div>

      {/* Bottom Persistent Follow-up Ask Bar (M4 Placeholder per PRD §6) */}
      <footer
        data-testid="bottom-ask-placeholder"
        className="flex items-center gap-2.5 rounded-xl border border-slate-200 bg-white px-4 py-2.5 shadow-sm"
      >
        <MessageSquare className="h-4 w-4 shrink-0 text-slate-400" />
        <input
          type="text"
          disabled
          value=""
          readOnly
          aria-label="追问输入框（M4 占位）"
          placeholder="💬 追问功能将在 M4（人话解释与追问）交付，当前支持实时转写、说话人改名与模拟会议回放…"
          className="flex-1 cursor-not-allowed rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-400"
        />
        <button
          type="button"
          disabled
          className="inline-flex items-center gap-1.5 rounded-lg bg-slate-200 px-3.5 py-1.5 text-xs font-semibold text-slate-400"
        >
          <Send className="h-3.5 w-3.5" />
          <span>发送 (M4)</span>
        </button>
      </footer>

      {/* First-Time Privacy Compliance Modal */}
      <PrivacyConsentModal
        open={privacyModalOpen}
        onConfirm={handleConfirmPrivacy}
        onCancel={cancelPrivacyConsent}
      />

      {/* Mock Meeting Audio / Script Replay Modal */}
      <ReplayUploadModal
        open={replayModalOpen}
        replaying={replaying}
        defaultTitle={meetingTitle}
        error={replayError}
        onClose={() => setReplayModalOpen(false)}
        onSubmit={handleReplaySubmit}
      />
    </div>
  );
}
