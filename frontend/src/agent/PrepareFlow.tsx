/**
 * Integrated pre-meeting prepare flow wired to real `/api/v1/agent/*` endpoints (M28-INT-001).
 *
 * Guarantees (`W28-12-01` ~ `W28-12-06`):
 * - Always allows manual-only or 0-topic start (zero history fetches if skipped).
 * - Only ended `live` historical meetings are eligible for graph-backed preparation.
 * - Reads historical source ONCE (`readPrepareSource`) and submits ONLY opaque slot metadata
 *   (`slot`, `category`, `refs`) to `submitAgentCandidates` — NEVER utterance text, titles, or questions.
 * - Checks `op.isCurrent()` after every `await` so stale responses never overwrite newer state.
 * - Editing a history candidate immediately detaches history binding (`sourceKind: 'typed'`).
 * - Before arming any `prepared` item: re-verifies freshness via `recheckPrepareSource`,
 *   resumes the paused LangGraph task with sorted `selected_slots`, verifies exact `DONE`
 *   echo, and releases the task best-effort.
 * - On `STALE` / `409` / `410` / errors: clears ONLY `prepared` items (never masquerades
 *   stale history items as `typed`) and preserves manual `typed` drafts untouched.
 * - `includeSelf` always defaults to `false`; hands ONLY short topic questions to `watchStore`.
 */

import { useEffect, useRef, useState } from 'react';
import { Button } from '../components/ui';
import type { HistoryMeetingItem } from '../types/contract';
import {
  classifyAgentError,
  type AgentApiTransport,
  type AgentCapabilities,
} from './api';
import {
  extractPrepareCandidates,
  MAX_WATCH_TOPICS,
  validateTopicQuestion,
} from './briefAdapter';
import {
  PrepareSourceError,
  readPrepareSource,
  recheckPrepareSource,
  type LoadedPrepareSource,
  type PrepareScopeReader,
} from './prepareSources';
import { createAgentSessionId, type AgentSessionController } from './session';
import { useWatchStore, type WatchTopicSourceKind } from './watchStore';

export type PrepareFlowApi = PrepareScopeReader & AgentApiTransport;

interface EditableTopicItem {
  id: string;
  slot: number | null;
  question: string;
  checked: boolean;
  sourceKind: WatchTopicSourceKind;
  originalQuestion: string;
}

interface ActiveTaskHandle {
  sessionId: string;
  taskId: string;
  generation: number;
  snapshot: string;
  pauseId: string | null;
}

export interface PrepareFlowProps {
  capabilities: AgentCapabilities;
  api?: PrepareFlowApi | null;
  sessionController: AgentSessionController;
  onArmed?: () => void;
  onClose?: () => void;
}

export function PrepareFlow({
  capabilities,
  api = null,
  sessionController,
  onArmed,
  onClose,
}: PrepareFlowProps) {
  const armTopics = useWatchStore((s) => s.armTopics);
  const [meetings, setMeetings] = useState<HistoryMeetingItem[]>([]);
  const [loadingList, setLoadingList] = useState(false);
  const [selectedMeetingId, setSelectedMeetingId] = useState('');
  const [loadedSource, setLoadedSource] = useState<LoadedPrepareSource | null>(null);
  const [items, setItems] = useState<EditableTopicItem[]>([]);
  const [skippedCount, setSkippedCount] = useState(0);
  const [typedDraft, setTypedDraft] = useState('');
  const [includeSelf, setIncludeSelf] = useState(false);
  const [statusMessage, setStatusMessage] = useState('');
  const [errorMessage, setErrorMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const activeTaskRef = useRef<ActiveTaskHandle | null>(null);
  const mountedRef = useRef(true);
  const listAbortRef = useRef<AbortController | null>(null);
  const apiRef = useRef(api);
  apiRef.current = api;

  async function cleanupTask(handle: ActiveTaskHandle | null, cancelFirst: boolean): Promise<void> {
    if (!handle || !apiRef.current) return;
    const client = apiRef.current;
    try {
      if (cancelFirst) {
        await client.cancelAgentTask(handle.sessionId, handle.taskId, handle.generation);
      }
    } catch {
      // Best-effort cleanup only.
    }
    try {
      await client.releaseAgentTask(handle.sessionId, handle.taskId, handle.generation);
    } catch {
      // Best-effort cleanup only.
    }
  }

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      listAbortRef.current?.abort();
      listAbortRef.current = null;
      const pending = activeTaskRef.current;
      activeTaskRef.current = null;
      void cleanupTask(pending, true);
    };
  }, []);

  async function handleLoadMeetings() {
    if (!api || busy) return;
    setErrorMessage('');
    setLoadingList(true);
    listAbortRef.current?.abort();
    const ac = new AbortController();
    listAbortRef.current = ac;
    try {
      const res = await api.listMeetings({ limit: 50, offset: 0 }, ac.signal);
      if (ac.signal.aborted || !mountedRef.current) return;
      const eligible = res.items.filter(
        (m) =>
          m.status === 'ended' &&
          m.source_mode === 'live' &&
          m.utterance_count > 0 &&
          (m as { is_mock?: boolean }).is_mock !== true,
      );
      setMeetings(eligible);
      setStatusMessage(
        eligible.length > 0
          ? `已加载 ${eligible.length} 场可核验历史会议。`
          : '暂无符合条件的已结束真实会议，可手填议题或直接开会。',
      );
    } catch {
      if (ac.signal.aborted || !mountedRef.current) return;
      setErrorMessage('读取历史会议列表失败，可直接手填议题或跳过准备开会。');
    } finally {
      if (listAbortRef.current === ac) listAbortRef.current = null;
      if (mountedRef.current) setLoadingList(false);
    }
  }

  async function handlePrepareFromHistory() {
    if (!api || !selectedMeetingId || busy) return;
    setErrorMessage('');
    setStatusMessage('正在核验历史资料并创建隔离准备任务…');
    setBusy(true);

    const priorTask = activeTaskRef.current;
    activeTaskRef.current = null;
    void cleanupTask(priorTask, true);

    const op = sessionController.beginOperation();
    let createdTask: ActiveTaskHandle | null = null;
    try {
      const loaded = await readPrepareSource(
        api,
        { meeting_id: selectedMeetingId, offset: 0 },
        op.signal,
      );
      if (!op.isCurrent()) return;

      const extracted = extractPrepareCandidates(loaded.snapshot, loaded.rows);
      const created = await api.createAgentTask(
        op.sessionId,
        {
          request_id: createAgentSessionId(),
          kind: 'prepare',
          generation: op.generation,
          scope: loaded.scope,
          snapshot: loaded.digest,
        },
        op.signal,
      );
      if (!op.isCurrent()) {
        void cleanupTask(
          {
            sessionId: op.sessionId,
            taskId: created.task_id,
            generation: op.generation,
            snapshot: loaded.digest,
            pauseId: null,
          },
          true,
        );
        return;
      }

      createdTask = {
        sessionId: op.sessionId,
        taskId: created.task_id,
        generation: op.generation,
        snapshot: loaded.digest,
        pauseId: null,
      };
      activeTaskRef.current = createdTask;

      // Strictly submit opaque slot metadata ONLY — zero raw text, titles, or questions.
      const submitted = await api.submitAgentCandidates(
        op.sessionId,
        created.task_id,
        {
          generation: op.generation,
          snapshot: loaded.digest,
          items: extracted.candidates.map(({ slot, category, refs }) => ({
            slot,
            category,
            refs,
          })),
        },
        op.signal,
      );
      if (!op.isCurrent()) {
        activeTaskRef.current = null;
        void cleanupTask(createdTask, true);
        return;
      }

      let pauseId: string | null = null;
      if (submitted.state === 'WAITING_INPUT') {
        const status = await api.getAgentTaskStatus(
          op.sessionId,
          created.task_id,
          op.generation,
          op.signal,
        );
        if (!op.isCurrent()) {
          activeTaskRef.current = null;
          void cleanupTask(createdTask, true);
          return;
        }
        if (status.state !== 'WAITING_INPUT') {
          activeTaskRef.current = null;
          void cleanupTask(createdTask, false);
          setLoadedSource(null);
          setItems((prev) => prev.filter((item) => item.sourceKind !== 'prepared'));
          setErrorMessage('准备任务状态已变化或已过期，已撤下历史候选题。');
          return;
        }
        pauseId = status.pause_id;
        createdTask.pauseId = pauseId;
      } else {
        activeTaskRef.current = null;
        void cleanupTask(createdTask, false);
      }

      const maxSlots = Math.min(capabilities.max_topics, MAX_WATCH_TOPICS);
      setLoadedSource(loaded);
      setSkippedCount(extracted.skippedCount);
      setItems((prev) => {
        const typedOnly = prev.filter((item) => item.sourceKind !== 'prepared');
        // M1: Preserve existing manual drafts first; cap prepared candidates to remaining slots.
        const remainingSlots = Math.max(0, maxSlots - typedOnly.length);
        const preparedItems: EditableTopicItem[] = extracted.candidates
          .slice(0, remainingSlots)
          .map((c) => ({
            id: `prep_${loaded.digest.slice(0, 8)}_${c.slot}`,
            slot: c.slot,
            question: c.question,
            checked: true,
            sourceKind: 'prepared',
            originalQuestion: c.question,
          }));
        return [...typedOnly, ...preparedItems];
      });
      setStatusMessage(
        pauseId
          ? `已生成 ${extracted.candidates.length} 项候选议题，等待你的明确确认。`
          : '本次历史会议未提取到可带入的候选议题，可手填或直接开会。',
      );
    } catch (err) {
      if (!op.isCurrent()) return;
      activeTaskRef.current = null;
      void cleanupTask(createdTask, true);
      setLoadedSource(null);
      setItems((prev) => prev.filter((item) => item.sourceKind !== 'prepared'));
      if (err instanceof PrepareSourceError) {
        setErrorMessage(err.message);
      } else {
        setErrorMessage(classifyAgentError(err).message);
      }
      setStatusMessage('');
    } finally {
      op.finish();
      if (mountedRef.current && sessionController.isCurrent(op.sessionId, op.generation)) {
        setBusy(false);
      }
    }
  }

  function handleToggle(id: string) {
    setItems((prev) =>
      prev.map((item) => (item.id === id ? { ...item, checked: !item.checked } : item)),
    );
    setErrorMessage('');
  }

  function handleEdit(id: string, value: string) {
    setItems((prev) =>
      prev.map((item) => {
        if (item.id !== id) return item;
        const detached = item.sourceKind === 'prepared' && value !== item.originalQuestion;
        return {
          ...item,
          question: value,
          slot: detached ? null : item.slot,
          sourceKind: detached ? 'typed' : item.sourceKind,
        };
      }),
    );
    setErrorMessage('');
  }

  function handleAddTyped() {
    const check = validateTopicQuestion(typedDraft);
    if (!check.ok) {
      setErrorMessage(check.message);
      return;
    }
    if (items.some((i) => i.question.trim() === check.value)) {
      setErrorMessage('已存在相同问题，未重复添加');
      return;
    }
    if (items.length >= MAX_WATCH_TOPICS) {
      setErrorMessage(`最多关注 ${MAX_WATCH_TOPICS} 项，第 ${MAX_WATCH_TOPICS + 1} 项不可加入`);
      return;
    }
    setItems((prev) => [
      ...prev,
      {
        id: `typed_${Date.now()}_${prev.length}`,
        slot: null,
        question: check.value,
        checked: true,
        sourceKind: 'typed',
        originalQuestion: check.value,
      },
    ]);
    setTypedDraft('');
    setErrorMessage('');
  }

  async function handleConfirmArm() {
    if (busy) return;
    setErrorMessage('');
    const chosen = items.filter((item) => item.checked);
    const chosenPrepared = chosen.filter((item) => item.sourceKind === 'prepared');

    setBusy(true);
    const op = sessionController.beginOperation();
    const taskHandle = activeTaskRef.current;
    try {
      if (chosenPrepared.length > 0) {
        if (!api || !loadedSource || !taskHandle || !taskHandle.pauseId) {
          if (!op.isCurrent() || !mountedRef.current) return;
          setItems((prev) => prev.filter((item) => item.sourceKind !== 'prepared'));
          setLoadedSource(null);
          setErrorMessage('历史来源复核不可用，已撤下历史候选题。手填草稿已保留，可重新选择或直接开会。');
          return;
        }
        await recheckPrepareSource(
          api,
          {
            scope: loadedSource.scope,
            digest: loadedSource.digest,
          },
          op.signal,
        );
        if (!op.isCurrent() || !mountedRef.current) {
          return;
        }
        const selectedSlots = chosenPrepared
          .map((item) => item.slot)
          .filter((s): s is number => typeof s === 'number')
          .sort((a, b) => a - b);

        const resumed = await api.resumeAgentTask(
          taskHandle.sessionId,
          taskHandle.taskId,
          {
            generation: taskHandle.generation,
            snapshot: taskHandle.snapshot,
            pause_id: taskHandle.pauseId,
            selected_slots: selectedSlots,
          },
          op.signal,
        );
        if (!op.isCurrent() || !mountedRef.current) {
          activeTaskRef.current = null;
          void cleanupTask(taskHandle, false);
          return;
        }
        activeTaskRef.current = null;
        void cleanupTask(taskHandle, false);

        if (
          resumed.state !== 'DONE' ||
          resumed.selected_slots.length !== selectedSlots.length ||
          resumed.selected_slots.some((s, idx) => s !== selectedSlots[idx])
        ) {
          setItems((prev) => prev.filter((item) => item.sourceKind !== 'prepared'));
          setLoadedSource(null);
          setErrorMessage('准备确认结果与所选槽位不一致，已撤下历史候选题。');
          return;
        }
      } else if (taskHandle) {
        activeTaskRef.current = null;
        void cleanupTask(taskHandle, true);
      }

      if (!op.isCurrent() || !mountedRef.current) return;
      const res = armTopics({
        topics: chosen.map((item) => ({
          question: item.question,
          sourceKind: item.sourceKind,
        })),
        includeSelf,
      });
      if (!res.ok) {
        setErrorMessage(res.message ?? '无法带入本场关注');
        return;
      }
      setStatusMessage(
        chosen.length > 0
          ? `已准备 ${chosen.length} 项关注议题，开始记录时自动绑定。`
          : '已清空待带入议题，可直接开始记录。',
      );
      onArmed?.();
    } catch (err) {
      if (!op.isCurrent() || !mountedRef.current) return;
      activeTaskRef.current = null;
      void cleanupTask(taskHandle, true);
      setItems((prev) => prev.filter((item) => item.sourceKind !== 'prepared'));
      setLoadedSource(null);
      if (err instanceof PrepareSourceError) {
        setErrorMessage('原历史资料已变化，已撤下历史候选题。手填草稿已保留，请核对后重新带入。');
      } else {
        setErrorMessage(classifyAgentError(err).message);
      }
    } finally {
      op.finish();
      if (mountedRef.current && sessionController.isCurrent(op.sessionId, op.generation)) {
        setBusy(false);
      }
    }
  }

  const selectedCount = items.filter((item) => item.checked).length;

  return (
    <div data-testid="w28-prepare-flow" className="mt-3 space-y-3 border-t border-hairline pt-3">
      {api ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="xs"
            variant="outline"
            disabled={loadingList || busy}
            onClick={() => void handleLoadMeetings()}
          >
            {loadingList ? '读取中…' : '选择历史会议'}
          </Button>
          {meetings.length > 0 && (
            <>
              <select
                aria-label="可核验历史会议"
                value={selectedMeetingId}
                onChange={(e) => setSelectedMeetingId(e.target.value)}
                className="min-w-0 flex-1 rounded-md border border-border-soft bg-canvas px-2 py-1 text-xs text-ink-primary"
              >
                <option value="">请选择已结束的真实会议…</option>
                {meetings.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.title || '未命名会议'}
                  </option>
                ))}
              </select>
              <Button
                size="xs"
                disabled={!selectedMeetingId || busy}
                onClick={() => void handlePrepareFromHistory()}
              >
                提取候选
              </Button>
            </>
          )}
        </div>
      ) : (
        <p className="text-xs text-ink-muted">
          当前未接入本机历史读取，仍可手填关注议题或直接开始会议。
        </p>
      )}

      {skippedCount > 0 && (
        <p className="text-[11px] text-ink-muted">
          已安全忽略 {skippedCount} 项未通过校验或含敏感标记的候选。
        </p>
      )}
      {statusMessage && (
        <p role="status" className="rounded-md bg-subtle px-2.5 py-1.5 text-xs text-ink-secondary">
          {statusMessage}
        </p>
      )}
      {errorMessage && (
        <p role="alert" className="rounded-md bg-status-danger/10 px-2.5 py-1.5 text-xs text-status-danger">
          {errorMessage}
        </p>
      )}

      {items.length > 0 && (
        <ul className="space-y-1.5">
          {items.map((item) => (
            <li
              key={item.id}
              className="flex items-center gap-2 rounded-lg border border-hairline bg-canvas px-2.5 py-1.5 text-xs"
            >
              <input
                type="checkbox"
                checked={item.checked}
                aria-label={`选择关注议题 ${item.question}`}
                onChange={() => handleToggle(item.id)}
              />
              <input
                type="text"
                value={item.question}
                aria-label={`编辑关注议题 ${item.id}`}
                onChange={(e) => handleEdit(item.id, e.target.value)}
                className="min-w-0 flex-1 rounded border border-border-soft bg-surface px-2 py-0.5 text-xs text-ink-primary"
              />
              <span className="shrink-0 rounded-full bg-subtle px-2 py-0.5 text-[10px] text-ink-secondary">
                {item.sourceKind === 'prepared' ? '历史候选' : '手填'}
              </span>
            </li>
          ))}
        </ul>
      )}

      <div className="flex items-center gap-1.5">
        <input
          type="text"
          value={typedDraft}
          placeholder={`手填关注议题（最多 ${MAX_WATCH_TOPICS} 项）`}
          aria-label="手填关注议题"
          onChange={(e) => setTypedDraft(e.target.value)}
          className="min-w-0 flex-1 rounded-md border border-border-soft bg-canvas px-2 py-1 text-xs text-ink-primary"
        />
        <Button size="xs" variant="outline" disabled={busy} onClick={handleAddTyped}>
          添加手填
        </Button>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <label className="inline-flex cursor-pointer items-center gap-1.5 text-ink-secondary">
          <input
            type="checkbox"
            checked={includeSelf}
            onChange={(e) => setIncludeSelf(e.target.checked)}
          />
          <span>允许使用我的定稿发言参与状态判定</span>
        </label>
        <div className="flex items-center gap-2">
          {onClose && (
            <Button size="xs" variant="ghost" disabled={busy} onClick={onClose}>
              跳过
            </Button>
          )}
          <Button size="xs" disabled={busy} onClick={() => void handleConfirmArm()}>
            带入本场（{selectedCount}）
          </Button>
        </div>
      </div>
    </div>
  );
}
