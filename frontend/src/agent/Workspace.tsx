/**
 * Gated prepare workspace integrating `PrepareFlow` (M28-FE-001 -> M28-INT-001).
 *
 * Focus/keyboard guarantees:
 * - Supports Escape to close & restore focus to trigger element.
 * - Aborts/invalidates active generation on unmount or close.
 * - Late responses from invalidated generations never mutate UI state.
 */

import { useEffect, useRef, useState, type RefObject } from 'react';
import { Button } from '../components/ui';
import { useConnectionStore } from '../stores/connectionStore';
import './agent.css';
import { type AgentCapabilities } from './api';
import { PrepareFlow, type PrepareFlowApi } from './PrepareFlow';
import { hasAgentTransport } from './registry';
import { AgentSessionController } from './session';

export interface AgentPrepareWorkspaceProps {
  capabilities: AgentCapabilities;
  triggerRef?: RefObject<HTMLButtonElement | null>;
  onClose: () => void;
  api?: PrepareFlowApi | null;
  onArmed?: () => void;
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

export function AgentPrepareWorkspace({
  capabilities,
  triggerRef,
  onClose,
  api,
  onArmed,
}: AgentPrepareWorkspaceProps) {
  const storeClient = useConnectionStore((s) => s.apiClient);
  const flowApi = resolveFlowApi(api, storeClient);
  const sessionRef = useRef<AgentSessionController | null>(null);
  const headingRef = useRef<HTMLHeadingElement | null>(null);
  const [statusNote, setStatusNote] = useState(
    `已核验本机能力 ${capabilities.version}（最多 ${capabilities.max_topics} 项）。仅在显式选定历史会议后发起准备，不影响正常开会。`,
  );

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
        <Button variant="ghost" size="sm" onClick={handleClose}>
          关闭
        </Button>
      </div>
      <p className="w28-prepare-meta">{statusNote}</p>
      {sessionRef.current && (
        <PrepareFlow
          capabilities={capabilities}
          api={flowApi}
          sessionController={sessionRef.current}
          onArmed={onArmed}
          onClose={handleClose}
        />
      )}
    </section>
  );
}
