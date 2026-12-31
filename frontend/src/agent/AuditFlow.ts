/**
 * In-memory flow controller for Wave 29 three-way audit UI (M29-FE-003).
 *
 * Guarantees (`AUDIT_HTTP.md §4–§5`, `W29-06-01..04`):
 * - Zero persistent storage (no web storage, no browser database, no SQLite) and zero meeting store imports.
 * - Switching `v3 -> v4` (or same-ID edit) atomically increments generation, aborts in-flight
 *   requests, cancels/releases prior backend task best-effort, and clears all items, drilldowns,
 *   evidence dialog content, pause ticket, and local suggestions.
 * - Submits ONLY opaque `AuditCandidateItem[]` (zero raw text, titles, or doc quotes) to backend.
 * - Local suggestion edits never mutate source chunks, never alter `verdict`/`status`, and trigger
 *   zero network requests.
 * - `keep_pending` preserves findings as pending — NEVER promotes them to confirmed facts.
 */

import type {
  AgentCreatedResponse,
  AgentReleasedResponse,
  AgentStatusResponse,
  AgentSubmittedResponse,
  AgentTerminalResponse,
  AuditCandidatesRequest,
  AuditCreateRequest,
  AuditResumeAction,
  AuditResumedResponse,
  AuditResumeRequest,
} from './api';
import { classifyAgentError } from './api';
import { createAgentSessionId, AgentSessionController } from './session';
import {
  AuditSnapshotController,
  AuditSnapshotError,
  type AuditScopeReader,
  type AuditScopeSelection,
  type LoadedAuditSnapshot,
} from './snapshot';
import { compareThreeWay, type AuditComparisonItem, type ThreeWayCompareResult } from '../review/agent/compare';

export interface AuditApiTransport {
  createAgentTask(
    sessionId: string,
    payload: AuditCreateRequest,
    signal?: AbortSignal,
  ): Promise<AgentCreatedResponse>;
  submitAgentCandidates(
    sessionId: string,
    taskId: string,
    payload: AuditCandidatesRequest,
    signal?: AbortSignal,
  ): Promise<AgentSubmittedResponse>;
  getAgentTaskStatus(
    sessionId: string,
    taskId: string,
    generation: number,
    signal?: AbortSignal,
  ): Promise<AgentStatusResponse>;
  resumeAuditTask?(
    sessionId: string,
    taskId: string,
    payload: AuditResumeRequest,
    signal?: AbortSignal,
  ): Promise<AuditResumedResponse>;
  cancelAgentTask(
    sessionId: string,
    taskId: string,
    generation: number,
    signal?: AbortSignal,
  ): Promise<AgentTerminalResponse>;
  releaseAgentTask(
    sessionId: string,
    taskId: string,
    generation: number,
    signal?: AbortSignal,
  ): Promise<AgentReleasedResponse>;
}

export type AuditFlowApi = AuditScopeReader & Partial<AuditApiTransport>;

export type AuditTaskStatus =
  | 'idle'
  | 'loading'
  | 'ready'
  | 'waiting_input'
  | 'kept_pending'
  | 'cancelled'
  | 'stale'
  | 'error';

export type EvidenceDialogStatus = 'closed' | 'loading' | 'verified' | 'stale' | 'error';

export interface ActiveAuditTask {
  sessionId: string;
  taskId: string;
  generation: number;
  snapshot: string;
  pauseId: string | null;
  pendingSlots: number[];
}

export interface AuditFlowState {
  generation: number;
  status: AuditTaskStatus;
  error: string | null;
  snapshot: LoadedAuditSnapshot | null;
  compareResult: ThreeWayCompareResult | null;
  items: AuditComparisonItem[];
  selectedItemId: string | null;
  evidenceStatus: EvidenceDialogStatus;
  evidenceMessage: string | null;
  activeTask: ActiveAuditTask | null;
  /** Ephemeral in-memory suggestion drafts keyed by item ID (never written back to PRD). */
  localSuggestions: Record<string, string>;
}

function hasFullAuditTransport(api: AuditFlowApi | null | undefined): api is AuditScopeReader & AuditApiTransport {
  if (!api) return false;
  return (
    typeof api.createAgentTask === 'function' &&
    typeof api.submitAgentCandidates === 'function' &&
    typeof api.getAgentTaskStatus === 'function' &&
    typeof api.cancelAgentTask === 'function' &&
    typeof api.releaseAgentTask === 'function'
  );
}

export class AuditFlowController {
  private readonly snapshotCtrl: AuditSnapshotController;
  private readonly sessionCtrl: AgentSessionController;
  private readonly onStateChange: (state: AuditFlowState) => void;
  private lastSelection: AuditScopeSelection | null = null;
  private evidenceVerifySeq = 0;
  private loadingSnapshot = false;
  private state: AuditFlowState = {
    generation: 0,
    status: 'idle',
    error: null,
    snapshot: null,
    compareResult: null,
    items: [],
    selectedItemId: null,
    evidenceStatus: 'closed',
    evidenceMessage: null,
    activeTask: null,
    localSuggestions: {},
  };

  constructor(
    onStateChange: (state: AuditFlowState) => void,
    options?: { sessionController?: AgentSessionController },
  ) {
    this.onStateChange = onStateChange;
    this.sessionCtrl = options?.sessionController ?? new AgentSessionController();
    this.snapshotCtrl = new AuditSnapshotController((newGen) => {
      this.state = {
        generation: newGen,
        status: this.loadingSnapshot ? 'loading' : 'stale',
        error: null,
        snapshot: null,
        compareResult: null,
        items: [],
        selectedItemId: null,
        evidenceStatus: 'closed',
        evidenceMessage: null,
        activeTask: null,
        localSuggestions: {},
      };
      this.emit();
    });
  }

  getState(): AuditFlowState {
    return this.state;
  }

  private emit(): void {
    this.onStateChange({ ...this.state, localSuggestions: { ...this.state.localSuggestions } });
  }

  private handleTaskError(api: AuditFlowApi, err: unknown): void {
    const recovery = classifyAgentError(err);
    const hadEvidence = this.state.evidenceStatus !== 'closed';
    if (recovery.shouldClearDraft) {
      // Invalidate the snapshot controller and outstanding re-reads as well
      // as the view so a late response cannot restore stale evidence.
      this.invalidateAll(recovery.kind === 'stale' ? 'stale' : 'error', api);
    }
    this.state = {
      ...this.state,
      status: recovery.kind === 'stale' ? 'stale' : recovery.kind === 'capacity' && this.state.activeTask?.pauseId ? 'waiting_input' : 'error',
      error: recovery.message,
      ...(recovery.shouldClearDraft && hadEvidence
        ? { evidenceStatus: 'stale' as const, evidenceMessage: recovery.message }
        : {}),
    };
    this.emit();
  }

  private async cleanupTaskBestEffort(api: AuditFlowApi | null | undefined, task: ActiveAuditTask | null): Promise<void> {
    if (!task || !hasFullAuditTransport(api)) return;
    try {
      await api.cancelAgentTask(task.sessionId, task.taskId, task.generation);
    } catch {
      // Best-effort cancellation on version switch
    }
    try {
      await api.releaseAgentTask(task.sessionId, task.taskId, task.generation);
    } catch {
      // Best-effort release on version switch
    }
  }

  async startAudit(api: AuditFlowApi, selection: AuditScopeSelection): Promise<void> {
    this.evidenceVerifySeq += 1;
    const previousTask = this.state.activeTask;
    this.lastSelection = selection;
    // Cancel any previous backend task in the background (never blocks atomic UI reset).
    void this.cleanupTaskBestEffort(api, previousTask);

    const op = this.sessionCtrl.beginOperation();
    let loaded: LoadedAuditSnapshot | null;
    this.loadingSnapshot = true;
    try {
      loaded = await this.snapshotCtrl.selectAndLoad(api, selection);
    } catch (err) {
      if (!op.isCurrent()) return;
      op.finish();
      const msg = err instanceof Error ? err.message : '加载三方材料失败';
      this.state = {
        ...this.state,
        status: 'error',
        error: msg,
        snapshot: null,
        compareResult: null,
        items: [],
        selectedItemId: null,
        evidenceStatus: 'closed',
        evidenceMessage: null,
        activeTask: null,
        localSuggestions: {},
      };
      this.emit();
      return;
    } finally {
      this.loadingSnapshot = false;
    }

    if (!loaded || !op.isCurrent()) {
      op.finish();
      return;
    }

    const compareResult = compareThreeWay({
      oldDoc: loaded.oldDoc,
      meetingUtterances: loaded.utterances,
      newDoc: loaded.newDoc,
    });

    const firstId = compareResult.items[0]?.id ?? null;
    this.state = {
      ...this.state,
      status: 'ready',
      error: null,
      snapshot: loaded,
      compareResult,
      items: compareResult.items,
      selectedItemId: firstId,
      evidenceStatus: 'closed',
      evidenceMessage: null,
      activeTask: null,
      localSuggestions: {},
    };
    this.emit();

    // Sync opaque candidate references to backend LangGraph `audit` task when transport is available.
    if (!hasFullAuditTransport(api)) {
      op.finish();
      return;
    }

    try {
      const created = await api.createAgentTask(
        op.sessionId,
        {
          request_id: createAgentSessionId(),
          kind: 'audit',
          generation: op.generation,
          scope: loaded.scope,
          snapshot: loaded.snapshot,
        },
        op.signal,
      );
      if (!op.isCurrent()) {
        // Task was created before superseding generation arrived; clean it up immediately.
        void this.cleanupTaskBestEffort(api, {
          sessionId: op.sessionId,
          taskId: created.task_id,
          generation: created.generation,
          snapshot: created.snapshot,
          pauseId: null,
          pendingSlots: [],
        });
        return;
      }

      const candidates = compareResult.toCandidates();
      const submitted = await api.submitAgentCandidates(
        op.sessionId,
        created.task_id,
        {
          generation: created.generation,
          snapshot: created.snapshot,
          items: candidates,
        },
        op.signal,
      );
      if (!op.isCurrent()) {
        // Task was superseded before candidate submission completed; clean it up immediately.
        void this.cleanupTaskBestEffort(api, {
          sessionId: op.sessionId,
          taskId: created.task_id,
          generation: created.generation,
          snapshot: created.snapshot,
          pauseId: null,
          pendingSlots: [],
        });
        return;
      }

      if (submitted.state === 'WAITING_INPUT') {
        const st = await api.getAgentTaskStatus(
          op.sessionId,
          created.task_id,
          created.generation,
          op.signal,
        );
        if (!op.isCurrent()) {
          // Task was superseded before status poll completed; clean it up immediately.
          void this.cleanupTaskBestEffort(api, {
            sessionId: op.sessionId,
            taskId: created.task_id,
            generation: created.generation,
            snapshot: created.snapshot,
            pauseId: null,
            pendingSlots: [],
          });
          return;
        }
        if (st.state === 'WAITING_INPUT') {
          this.state = {
            ...this.state,
            status: 'waiting_input',
            activeTask: {
              sessionId: op.sessionId,
              taskId: created.task_id,
              generation: created.generation,
              snapshot: created.snapshot,
              pauseId: st.pause_id,
              pendingSlots: [...st.slots],
            },
          };
          this.emit();
        } else {
          // GET /status can report a terminal state with HTTP 200. None of
          // those responses grants a live pause for the submitted findings.
          const stale = st.state === 'STALE';
          this.invalidateAll(stale ? 'stale' : 'error', api);
          this.state = {
            ...this.state,
            error: stale ? '原资料已变化，已清空草稿，请重新选择。' : '核查任务已失效，请重新选择资料。',
          };
          this.emit();
        }
      } else {
        this.state = {
          ...this.state,
          status: 'ready',
          activeTask: {
            sessionId: op.sessionId,
            taskId: created.task_id,
            generation: created.generation,
            snapshot: created.snapshot,
            pauseId: null,
            pendingSlots: [],
          },
        };
        this.emit();
      }
      op.finish();
    } catch (err) {
      if (!op.isCurrent()) return;
      op.finish();
      this.handleTaskError(api, err);
    }
  }

  async resumeAudit(
    api: AuditFlowApi & {
      resumeAuditTask?: (
        sessionId: string,
        taskId: string,
        payload: { generation: number; snapshot: string; pause_id: string; action: AuditResumeAction },
        signal?: AbortSignal,
      ) => Promise<{ state: string; action: string; pending_slots: number[] }>;
    },
    action: AuditResumeAction,
  ): Promise<void> {
    const task = this.state.activeTask;
    if (!task) return;

    const expectedTaskId = task.taskId;
    const expectedTaskGen = task.generation;
    const expectedStateGen = this.state.generation;

    if (action === 'reselect' || action === 'cancel') {
      if (task.pauseId && typeof api.resumeAuditTask === 'function') {
        try {
          await api.resumeAuditTask(task.sessionId, task.taskId, {
            generation: task.generation,
            snapshot: task.snapshot,
            pause_id: task.pauseId,
            action,
          });
        } catch {
          // Proceed with local invalidation even if remote already expired
        }
      }
      if (
        this.state.activeTask?.taskId !== expectedTaskId ||
        this.state.activeTask?.generation !== expectedTaskGen ||
        this.state.generation !== expectedStateGen
      ) {
        return;
      }
      this.invalidateAll('cancelled');
      return;
    }

    // `keep_pending`: NEVER promotes pending items to confirmed facts.
    if (task.pauseId && typeof api.resumeAuditTask === 'function') {
      try {
        const res = await api.resumeAuditTask(task.sessionId, task.taskId, {
          generation: task.generation,
          snapshot: task.snapshot,
          pause_id: task.pauseId,
          action: 'keep_pending',
        });
        if (
          this.state.activeTask?.taskId !== expectedTaskId ||
          this.state.activeTask?.generation !== expectedTaskGen ||
          this.state.generation !== expectedStateGen
        ) {
          return;
        }
        this.state = {
          ...this.state,
          status: 'kept_pending',
          activeTask: { ...task, pauseId: null, pendingSlots: [...res.pending_slots] },
          error: null,
        };
        this.emit();
      } catch (err) {
        if (
          this.state.activeTask?.taskId !== expectedTaskId ||
          this.state.activeTask?.generation !== expectedTaskGen ||
          this.state.generation !== expectedStateGen
        ) {
          return;
        }
        this.handleTaskError(api, err);
      }
      return;
    }

    this.state = {
      ...this.state,
      status: 'kept_pending',
      activeTask: { ...task, pauseId: null },
    };
    this.emit();
  }

  selectItem(itemId: string): void {
    if (!this.state.items.some((i) => i.id === itemId)) return;
    this.state = { ...this.state, selectedItemId: itemId };
    this.emit();
  }

  /** Local ephemeral suggestion only — never writes back to PRD or alters verdict/status. */
  updateLocalSuggestion(itemId: string, text: string): void {
    if (!this.state.items.some((i) => i.id === itemId)) return;
    this.state = {
      ...this.state,
      localSuggestions: {
        ...this.state.localSuggestions,
        [itemId]: text,
      },
    };
    this.emit();
  }

  async openEvidenceWithReverify(api: AuditFlowApi, itemId: string): Promise<void> {
    if (!this.lastSelection || !this.state.snapshot) {
      this.state = {
        ...this.state,
        selectedItemId: itemId,
        evidenceStatus: 'stale',
        evidenceMessage: '原文复读失败或任务已失效，已隐藏原话内容，请重新核查',
      };
      this.emit();
      return;
    }

    const verifySeq = ++this.evidenceVerifySeq;
    const gen = this.state.generation;
    const previousTask = this.state.activeTask;
    this.state = {
      ...this.state,
      selectedItemId: itemId,
      evidenceStatus: 'loading',
      evidenceMessage: null,
    };
    this.emit();

    try {
      const fresh = await this.snapshotCtrl.verifyUnchanged(api, this.lastSelection);
      if (this.evidenceVerifySeq !== verifySeq || this.state.generation !== gen || !fresh) {
        return;
      }
      this.state = {
        ...this.state,
        evidenceStatus: 'verified',
        evidenceMessage: null,
      };
      this.emit();
    } catch (err) {
      if (this.evidenceVerifySeq !== verifySeq) {
        if (
          err instanceof AuditSnapshotError &&
          err.code === 'STALE' &&
          this.state.status === 'stale' &&
          this.state.snapshot === null
        ) {
          void this.cleanupTaskBestEffort(api, previousTask);
          this.sessionCtrl.invalidate();
        }
        return;
      }
      if (err instanceof AuditSnapshotError && err.code !== 'UNAVAILABLE') {
        if (!this.state.activeTask) void this.cleanupTaskBestEffort(api, previousTask);
        this.invalidateAll('stale', api);
        this.state = {
          ...this.state,
          evidenceStatus: 'stale',
          evidenceMessage: '原文复读失败或任务已失效，已隐藏原话内容，请重新核查',
        };
        this.emit();
        return;
      }
      this.state = {
        ...this.state,
        evidenceStatus: 'error',
        evidenceMessage: '原文复读失败或任务已失效，已隐藏原话内容，请重新核查',
      };
      this.emit();
    }
  }

  closeEvidence(): void {
    this.evidenceVerifySeq += 1;
    this.state = {
      ...this.state,
      evidenceStatus: 'closed',
      evidenceMessage: null,
    };
    this.emit();
  }

  invalidateAll(nextStatus: AuditTaskStatus = 'idle', api?: AuditFlowApi | null): void {
    this.evidenceVerifySeq += 1;
    this.lastSelection = null;
    const previousTask = this.state.activeTask;
    void this.cleanupTaskBestEffort(api, previousTask);
    this.sessionCtrl.invalidate();
    this.snapshotCtrl.invalidate();
    this.state = {
      ...this.state,
      status: nextStatus,
      error: null,
      snapshot: null,
      compareResult: null,
      items: [],
      selectedItemId: null,
      evidenceStatus: 'closed',
      evidenceMessage: null,
      activeTask: null,
      localSuggestions: {},
    };
    this.emit();
  }
}
