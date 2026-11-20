import { useState } from 'react';
import {
  Activity,
  AlertCircle,
  Pause,
  Play,
  Radio,
  Sparkles,
  Square,
  Trash2,
} from 'lucide-react';
import { useConnectionStore } from '../stores/connectionStore';
import type { ControlAction } from '../types/contract';

export function MeetingPage() {
  const {
    wsState,
    serverStatus,
    heartbeatLatencyMs,
    lastWsError,
    eventLog,
    sendControl,
    sendPing,
    clearEventLog,
  } = useConnectionStore();

  const [meetingTitle, setMeetingTitle] = useState('M1 骨架联调演示会议');
  const [actionError, setActionError] = useState<string | null>(null);

  const isConnected = wsState === 'connected';
  const currentState = serverStatus?.state ?? 'idle';

  const triggerControl = (action: ControlAction) => {
    setActionError(null);
    try {
      sendControl(action, action === 'start' ? meetingTitle : undefined);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    }
  };

  const triggerPing = () => {
    setActionError(null);
    try {
      sendPing();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-6">
      <div className="rounded-xl border border-indigo-200 bg-indigo-50/70 p-4">
        <div className="flex items-start gap-3">
          <Radio className="mt-0.5 h-5 w-5 shrink-0 text-indigo-600" />
          <div className="text-sm text-indigo-950">
            <div className="font-semibold">M1 骨架阶段 — 会议页占位壳</div>
            <p className="mt-1 text-indigo-900/80">
              本页面用于验证 <code className="rounded bg-white/80 px-1 py-0.5 text-xs">/ws/events</code>{' '}
              WebSocket 鉴权连接、15 秒 <code className="rounded bg-white/80 px-1 py-0.5 text-xs">ping/pong</code>{' '}
              心跳保活以及 <code className="rounded bg-white/80 px-1 py-0.5 text-xs">control</code>（start / pause /
              stop）状态机回执。Windows 双路声卡采集（WASAPI Loopback）与实时转写/人话解释将在 M3~M4 交付。
            </p>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm lg:col-span-2">
          <h2 className="text-base font-bold text-slate-900">控制指令联调（control）</h2>
          <p className="mt-1 text-xs text-slate-500">
            点击按钮向本地后端发送 Contract 01 §4.1 控制帧并观察实时状态回执。
          </p>

          <div className="mt-4">
            <label
              htmlFor="meeting-title-input"
              className="block text-xs font-semibold text-slate-700"
            >
              会议标题（随 start 指令发送）
            </label>
            <input
              id="meeting-title-input"
              type="text"
              value={meetingTitle}
              onChange={(e) => setMeetingTitle(e.target.value)}
              placeholder="例如：订单中心需求评审"
              className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
            />
          </div>

          <div className="mt-4 flex flex-wrap gap-2.5">
            <button
              type="button"
              disabled={!isConnected}
              onClick={() => triggerControl('start')}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white shadow-sm hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-slate-300"
            >
              <Play className="h-4 w-4" />
              <span>开始 (start)</span>
            </button>

            <button
              type="button"
              disabled={!isConnected}
              onClick={() => triggerControl('pause')}
              className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-4 py-2 text-sm font-medium text-amber-900 hover:bg-amber-100 disabled:cursor-not-allowed disabled:border-slate-200 disabled:bg-slate-100 disabled:text-slate-400"
            >
              <Pause className="h-4 w-4" />
              <span>暂停 (pause)</span>
            </button>

            <button
              type="button"
              disabled={!isConnected}
              onClick={() => triggerControl('stop')}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-300 bg-rose-50 px-4 py-2 text-sm font-medium text-rose-900 hover:bg-rose-100 disabled:cursor-not-allowed disabled:border-slate-200 disabled:bg-slate-100 disabled:text-slate-400"
            >
              <Square className="h-4 w-4" />
              <span>停止 (stop)</span>
            </button>

            <button
              type="button"
              disabled={!isConnected}
              onClick={() => triggerControl('explain_now')}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:text-slate-400"
            >
              <Sparkles className="h-4 w-4" />
              <span>立即解释 (explain_now)</span>
            </button>

            <button
              type="button"
              disabled={!isConnected}
              onClick={triggerPing}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:text-slate-400"
            >
              <Activity className="h-4 w-4" />
              <span>手动心跳 (ping)</span>
            </button>
          </div>

          {actionError ? (
            <div className="mt-3 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{actionError}</span>
            </div>
          ) : null}

          {lastWsError ? (
            <div className="mt-3 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>
                服务端 WS 错误 [{lastWsError.code}]：{lastWsError.message}
              </span>
            </div>
          ) : null}
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="text-base font-bold text-slate-900">实时状态快照</h2>
          <dl className="mt-4 space-y-3 text-sm">
            <div className="flex items-center justify-between border-b border-slate-100 pb-2">
              <dt className="text-slate-500">WebSocket 状态</dt>
              <dd className="font-semibold text-slate-900">{wsState}</dd>
            </div>
            <div className="flex items-center justify-between border-b border-slate-100 pb-2">
              <dt className="text-slate-500">会议状态机</dt>
              <dd
                data-testid="meeting-state-value"
                className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-bold text-indigo-700"
              >
                {currentState}
              </dd>
            </div>
            <div className="flex items-center justify-between border-b border-slate-100 pb-2">
              <dt className="text-slate-500">心跳延迟</dt>
              <dd className="font-mono text-xs text-slate-700">
                {heartbeatLatencyMs !== null ? `${heartbeatLatencyMs} ms` : '等待 pong'}
              </dd>
            </div>
            <div className="flex items-center justify-between border-b border-slate-100 pb-2">
              <dt className="text-slate-500">Loopback 电平（他人）</dt>
              <dd className="font-mono text-xs text-slate-700">
                {(serverStatus?.audio_levels?.loopback ?? 0).toFixed(2)}
              </dd>
            </div>
            <div className="flex items-center justify-between">
              <dt className="text-slate-500">麦克风电平（我）</dt>
              <dd className="font-mono text-xs text-slate-700">
                {(serverStatus?.audio_levels?.mic ?? 0).toFixed(2)}
              </dd>
            </div>
          </dl>
        </section>
      </div>

      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-base font-bold text-slate-900">WebSocket 事件与回执日志</h2>
            <p className="mt-0.5 text-xs text-slate-500">
              仅展示协议信封摘要（绝不包含认证 Token 或密钥）。
            </p>
          </div>
          <button
            type="button"
            onClick={clearEventLog}
            className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-600 hover:bg-slate-50"
          >
            <Trash2 className="h-3.5 w-3.5" />
            <span>清空</span>
          </button>
        </div>

        <div className="mt-4 max-h-72 overflow-y-auto rounded-lg border border-slate-200 bg-slate-950 p-3 font-mono text-xs text-slate-200">
          {eventLog.length === 0 ? (
            <div className="py-6 text-center text-slate-400">
              尚未收到 WebSocket 事件帧（等待本地后端就绪并建立 /ws/events 连接）
            </div>
          ) : (
            <ul className="space-y-1.5">
              {eventLog.map((item) => (
                <li key={item.id} className="flex items-start gap-2 leading-relaxed">
                  <span
                    className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-bold ${
                      item.direction === 'out'
                        ? 'bg-sky-900 text-sky-200'
                        : 'bg-emerald-900 text-emerald-200'
                    }`}
                  >
                    {item.direction === 'out' ? 'FE→BE' : 'BE→FE'}
                  </span>
                  <span className="shrink-0 text-slate-400">#{item.seq}</span>
                  <span className="shrink-0 text-amber-300">[{item.type}]</span>
                  <span className="break-all text-slate-100">{item.summary}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>
    </div>
  );
}
