/**
 * Gated prepare workspace integrating `PrepareFlow` (M28-FE-001 -> M28-INT-001).
 *
 * Focus/keyboard guarantees:
 * - Supports Escape to close & restore focus to trigger element.
 * - Aborts/invalidates active generation on unmount or close.
 * - Late responses from invalidated generations never mutate UI state.
 */

import { useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type RefObject } from 'react';
import { Button } from '../components/ui';
import { useConnectionStore } from '../stores/connectionStore';
import {
  buildCrossMeetingLineage,
  deriveLineageScopeKey,
  type LineageCatalogMeetingRef,
} from '../review/agent/lineage';
import type { OrderType, PaymentState } from '../review/agent/evaluate';
import type { TargetObjectScope } from '../review/agent/impact';
import type { DraftVersion } from '../review/agent/scenarios';
import type { HistoryMeetingItem, KbDocumentSummary, KnowledgeBaseSummary } from '../types/contract';
import './agent.css';
import { type AgentCapabilities } from './api';
import { AuditView, type AuditViewProps } from './AuditView';
import type { FetchMeetingSegmentsFn, MeetingSegmentsReader } from './bookmarkAdapter';
import { Coach } from './Coach';
import { PrepareFlow, type PrepareFlowApi } from './PrepareFlow';
import { PriorPicker } from './PriorPicker';
import {
  getRegisteredAgentViews,
  hasAgentTransport,
  type AgentWorkspaceViewId,
} from './registry';
import { AgentSessionController } from './session';
import { Timeline } from './Timeline';
import type { LineageLoadedMeeting, LineageMeetingChoice } from './topicScope';
import {
  ValidationFlow,
  type ValidationFlowApi,
  type ValidationFlowMaterials,
  type ValidationFlowStage,
} from './ValidationFlow';

export interface AgentWorkspaceW30Props {
  meetings?: LineageMeetingChoice[];
  loadedMeetings?: readonly LineageLoadedMeeting[];
  catalogMeetings?: readonly LineageCatalogMeetingRef[];
  initialCurrentMeetingId?: string;
  initialPriorIds?: string[];
  initialTopic?: string;
  fetchMeetingSegments?: FetchMeetingSegmentsFn;
  onJumpToSource?: (ref: { meeting_id: string; row: number; utterance_id: string }) => void;
}

export interface AgentWorkspaceW31Props {
  api?: ValidationFlowApi | null;
  knowledgeBases?: KnowledgeBaseSummary[];
  documents?: KbDocumentSummary[];
  meetings?: Array<HistoryMeetingItem & { offset: number }>;
  darkMode?: boolean;
  initialSelection?: AuditViewProps['initialSelection'];
  initialMaterials?: ValidationFlowMaterials;
  initialDraftVersion?: DraftVersion;
  initialOrderType?: OrderType;
  initialPaymentState?: PaymentState;
  initialElapsedMinutes?: number;
  autoStartTask?: boolean;
  targetObjectScope?: TargetObjectScope;
}

export interface AgentPrepareWorkspaceProps {
  capabilities: AgentCapabilities;
  triggerRef?: RefObject<HTMLButtonElement | null>;
  onClose: () => void;
  api?: PrepareFlowApi | null;
  onArmed?: () => void;
  /** Optional opt-in overrides for isolated tests; default to compile-time `__W28_AGENT_BUILD__` / `__W29_AUDIT_BUILD__` / `__W30_LINEAGE_BUILD__` / `__W31_VALIDATION_BUILD__` / `__W31_LOCAL_FILES_BUILD__`. */
  agentBuildEnabled?: boolean;
  auditBuildEnabled?: boolean;
  lineageBuildEnabled?: boolean;
  validationBuildEnabled?: boolean;
  localFilesBuildEnabled?: boolean;
  auditProps?: Omit<AuditViewProps, 'api'> & { api?: AuditViewProps['api'] };
  w30Props?: AgentWorkspaceW30Props;
  w31Props?: AgentWorkspaceW31Props;
}

function resolveFlowApi(explicit: PrepareFlowApi | null | undefined, fallback: unknown): PrepareFlowApi | null {
  const candidate = explicit !== undefined ? explicit : fallback;
  if (
    hasAgentTransport(candidate) &&
    typeof (candidate as Partial<PrepareFlowApi>).listMeetings === 'function' &&
    typeof (candidate as Partial<PrepareFlowApi>).getMeetingUtterances === 'function'
  ) {
    return candidate as PrepareFlowApi;
  }
  return null;
}

function resolveValidationApi(
  explicitW31: ValidationFlowApi | null | undefined,
  explicitWorkspace: PrepareFlowApi | null | undefined,
  fallback: unknown,
): ValidationFlowApi | null {
  const candidate =
    explicitW31 !== undefined
      ? explicitW31
      : explicitWorkspace !== undefined
        ? explicitWorkspace
        : fallback;
  if (typeof candidate === 'object' && candidate !== null) {
    const obj = candidate as Partial<ValidationFlowApi>;
    if (
      (typeof obj.listMeetings === 'function' && typeof obj.getMeetingUtterances === 'function') ||
      typeof obj.createAgentTask === 'function'
    ) {
      return candidate as ValidationFlowApi;
    }
  }
  return null;
}

const VIEW_TAB_LABELS: Record<AgentWorkspaceViewId, string> = {
  prepare: '本场关注准备',
  audit: '三方核查',
  'history-line': '跨会脉络',
  coach: '业务复习',
  checks: '验收核查',
  impact: '研发影响',
};

export function AgentPrepareWorkspace({
  capabilities,
  triggerRef,
  onClose,
  api,
  onArmed,
  agentBuildEnabled,
  auditBuildEnabled,
  lineageBuildEnabled,
  validationBuildEnabled,
  localFilesBuildEnabled,
  auditProps,
  w30Props,
  w31Props,
}: AgentPrepareWorkspaceProps) {
  const storeClient = useConnectionStore((s) => s.apiClient);
  const flowApi = resolveFlowApi(api, storeClient);
  const validationApi = resolveValidationApi(w31Props?.api, api, storeClient);
  const registeredViews = getRegisteredAgentViews(capabilities, {
    agentBuildEnabled,
    auditBuildEnabled,
    lineageBuildEnabled,
    validationBuildEnabled,
  });
  const canShowAudit = registeredViews.includes('audit');
  const canShowLineage = registeredViews.includes('history-line');
  const canShowCoach = registeredViews.includes('coach');
  const canShowChecks = registeredViews.includes('checks');
  const canShowImpact = registeredViews.includes('impact');
  const canShowValidation = canShowChecks || canShowImpact;
  const [activeView, setActiveView] = useState<AgentWorkspaceViewId>('prepare');
  const [w31TabSyncNonce, setW31TabSyncNonce] = useState(0);
  const [w30CurrentMeetingId, setW30CurrentMeetingId] = useState(
    w30Props?.initialCurrentMeetingId ?? w30Props?.loadedMeetings?.[0]?.meeting.id ?? '',
  );
  const [w30PriorIds, setW30PriorIds] = useState<string[]>(w30Props?.initialPriorIds ?? []);
  const [w30Topic, setW30Topic] = useState(w30Props?.initialTopic ?? '');
  const [w30DerivedNonce, setW30DerivedNonce] = useState(0);
  const sessionRef = useRef<AgentSessionController | null>(null);
  const headingRef = useRef<HTMLHeadingElement | null>(null);
  const tabRefs = useRef<Partial<Record<AgentWorkspaceViewId, HTMLButtonElement | null>>>({});
  const [statusNote, setStatusNote] = useState(
    `已核验本机能力 ${capabilities.version}（最多 ${capabilities.max_topics} 项）。仅在显式选定历史会议后发起准备，不影响正常开会。`,
  );

  // Fall back safely if runtime capability or gate flags remove the currently active view.
  useEffect(() => {
    if (!registeredViews.includes(activeView)) {
      setActiveView('prepare');
    }
  }, [activeView, registeredViews]);

  const w30LoadedMeetings = useMemo<readonly LineageLoadedMeeting[]>(() => {
    if (!canShowLineage && !canShowCoach) return [];
    const pool = w30Props?.loadedMeetings ?? [];
    if (pool.length === 0) return [];
    const selectedSet = new Set<string>(
      [w30CurrentMeetingId, ...w30PriorIds].filter((id) => id.length > 0),
    );
    if (selectedSet.size === 0) return [];
    return pool.filter((m) => selectedSet.has(m.meeting.id));
  }, [canShowLineage, canShowCoach, w30Props?.loadedMeetings, w30CurrentMeetingId, w30PriorIds]);

  const w30ScopeKey = useMemo(
    () => deriveLineageScopeKey(w30CurrentMeetingId, w30PriorIds, w30Topic),
    [w30CurrentMeetingId, w30PriorIds, w30Topic],
  );

  const isW30TabActive =
    (canShowLineage && activeView === 'history-line') ||
    (canShowCoach && activeView === 'coach');

  const w30LineageResult = useMemo(() => {
    if (!isW30TabActive || w30LoadedMeetings.length === 0) return null;
    return buildCrossMeetingLineage({
      selectedMeetings: w30LoadedMeetings,
      topic: w30Topic,
      catalogMeetings: w30Props?.catalogMeetings,
      currentMeetingId: w30CurrentMeetingId || undefined,
    });
  }, [
    isW30TabActive,
    w30LoadedMeetings,
    w30Topic,
    w30Props?.catalogMeetings,
    w30CurrentMeetingId,
  ]);

  function handleTabKeyDown(ev: ReactKeyboardEvent<HTMLDivElement>) {
    if (registeredViews.length <= 1) return;
    const currentIndex = registeredViews.indexOf(activeView);
    if (currentIndex < 0) return;
    let nextIndex = -1;
    if (ev.key === 'ArrowRight') {
      nextIndex = (currentIndex + 1) % registeredViews.length;
    } else if (ev.key === 'ArrowLeft') {
      nextIndex = (currentIndex - 1 + registeredViews.length) % registeredViews.length;
    } else if (ev.key === 'Home') {
      nextIndex = 0;
    } else if (ev.key === 'End') {
      nextIndex = registeredViews.length - 1;
    }
    if (nextIndex >= 0) {
      ev.preventDefault();
      const nextView = registeredViews[nextIndex]!;
      setActiveView(nextView);
      if (nextView === 'checks' || nextView === 'impact') {
        setW31TabSyncNonce((n) => n + 1);
      }
      tabRefs.current[nextView]?.focus();
    }
  }

  if (sessionRef.current === null) {
    sessionRef.current = new AgentSessionController({
      onTimeout: () => {
        setStatusNote('准备操作已超过 30 秒，已取消本次代次。');
      },
    });
  }

  useEffect(() => {
    headingRef.current?.focus();
    const controller = sessionRef.current;
    return () => {
      controller?.resetSession();
    };
  }, []);

  useEffect(() => {
    function handleKeyDown(ev: KeyboardEvent) {
      if (ev.defaultPrevented) return;
      if (ev.key === 'Escape') {
        ev.preventDefault();
        sessionRef.current?.invalidate();
        onClose();
        triggerRef?.current?.focus();
      }
    }
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [onClose, triggerRef]);

  function handleClose() {
    sessionRef.current?.invalidate();
    onClose();
    triggerRef?.current?.focus();
  }

  return (
    <section
      aria-label="本场关注准备工作区"
      className="w28-prepare-shell"
      data-agent-version={capabilities.version}
    >
      <div className="w28-prepare-header">
        <h3 ref={headingRef} tabIndex={-1} className="w28-prepare-title">
          本场关注准备（隔离壳层）
        </h3>
        <div className="flex items-center gap-2">
          {registeredViews.length > 1 && (
            <div
              role="tablist"
              aria-label="Agent 工作区视图"
              onKeyDown={handleTabKeyDown}
              className="flex items-center gap-1"
            >
              {registeredViews.map((viewId) => (
                <button
                  key={viewId}
                  ref={(el) => {
                    tabRefs.current[viewId] = el;
                  }}
                  type="button"
                  role="tab"
                  data-testid={`agent-tab-${viewId}`}
                  aria-selected={activeView === viewId}
                  tabIndex={activeView === viewId ? 0 : -1}
                  onClick={() => {
                    setActiveView(viewId);
                    if (viewId === 'checks' || viewId === 'impact') {
                      setW31TabSyncNonce((n) => n + 1);
                    }
                  }}
                  className={`rounded px-2 py-0.5 text-xs ${
                    activeView === viewId
                      ? 'bg-indigo-600 text-white'
                      : 'border border-slate-300 text-slate-700 dark:border-slate-600 dark:text-slate-200'
                  }`}
                >
                  {VIEW_TAB_LABELS[viewId]}
                </button>
              ))}
            </div>
          )}
          <Button variant="ghost" size="sm" onClick={handleClose}>
            关闭
          </Button>
        </div>
      </div>
      <p className="w28-prepare-meta">{statusNote}</p>
      {canShowAudit && activeView === 'audit' ? (
        <AuditView
          api={(auditProps?.api ?? flowApi) as AuditViewProps['api']}
          knowledgeBases={auditProps?.knowledgeBases ?? []}
          documents={auditProps?.documents ?? []}
          meetings={auditProps?.meetings ?? []}
          darkMode={auditProps?.darkMode}
          initialSelection={auditProps?.initialSelection}
          controllerRef={auditProps?.controllerRef}
        />
      ) : canShowLineage && activeView === 'history-line' ? (
        <div className="space-y-4" data-testid="w30-workspace-history-line">
          {w30Props?.meetings && w30Props.meetings.length > 0 ? (
            <PriorPicker
              meetings={w30Props.meetings}
              currentMeetingId={w30CurrentMeetingId}
              selectedPriorIds={w30PriorIds}
              topic={w30Topic}
              onCurrentMeetingChange={(meetingId) => {
                setW30CurrentMeetingId(meetingId);
                setW30PriorIds((prev) => prev.filter((id) => id !== meetingId));
              }}
              onPriorIdsChange={setW30PriorIds}
              onTopicChange={setW30Topic}
              onInvalidate={() => setW30DerivedNonce((n) => n + 1)}
              onSubmit={() => setW30DerivedNonce((n) => n + 1)}
            />
          ) : null}
          <Timeline
            key={`${w30ScopeKey}-${w30DerivedNonce}`}
            result={w30LineageResult}
            scopeKey={w30ScopeKey}
            onJumpToSource={w30Props?.onJumpToSource}
            onDerivedReset={() => setW30DerivedNonce((n) => n + 1)}
          />
        </div>
      ) : canShowCoach && activeView === 'coach' ? (
        <div data-testid="w30-workspace-coach">
          <Coach
            key={`${w30ScopeKey}-${w30DerivedNonce}`}
            selectedMeetings={w30LoadedMeetings}
            lineageResult={w30LineageResult}
            topic={w30Topic}
            scopeKey={w30ScopeKey}
            api={flowApi as unknown as MeetingSegmentsReader | null}
            fetchMeetingSegments={w30Props?.fetchMeetingSegments}
            onJumpToSource={w30Props?.onJumpToSource}
          />
        </div>
      ) : canShowValidation && (activeView === 'checks' || activeView === 'impact') ? (
        <div data-testid={`w31-workspace-${activeView}`}>
          <ValidationFlow
            api={validationApi}
            knowledgeBases={w31Props?.knowledgeBases ?? auditProps?.knowledgeBases ?? []}
            documents={w31Props?.documents ?? auditProps?.documents ?? []}
            meetings={w31Props?.meetings ?? auditProps?.meetings ?? []}
            darkMode={w31Props?.darkMode ?? auditProps?.darkMode}
            initialSelection={w31Props?.initialSelection ?? auditProps?.initialSelection}
            initialMaterials={w31Props?.initialMaterials}
            initialDraftVersion={w31Props?.initialDraftVersion}
            initialOrderType={w31Props?.initialOrderType}
            initialPaymentState={w31Props?.initialPaymentState}
            initialElapsedMinutes={w31Props?.initialElapsedMinutes}
            autoStartTask={w31Props?.autoStartTask}
            targetObjectScope={w31Props?.targetObjectScope}
            controlledStage={activeView as ValidationFlowStage}
            stageSyncNonce={w31TabSyncNonce}
            onStageChange={(nextStage) => {
              if (nextStage === 'checks' && canShowChecks) {
                setActiveView('checks');
              } else if (nextStage === 'impact' && canShowImpact) {
                setActiveView('impact');
              }
            }}
            agentBuildEnabled={agentBuildEnabled}
            auditBuildEnabled={auditBuildEnabled}
            lineageBuildEnabled={lineageBuildEnabled}
            validationBuildEnabled={validationBuildEnabled}
            localFilesBuildEnabled={localFilesBuildEnabled}
          />
        </div>
      ) : (
        sessionRef.current && (
          <PrepareFlow
            capabilities={capabilities}
            api={flowApi}
            sessionController={sessionRef.current}
            onArmed={onArmed}
            onClose={handleClose}
          />
        )
      )}
    </section>
  );
}
