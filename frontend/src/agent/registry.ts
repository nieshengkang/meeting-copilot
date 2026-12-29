/**
 * Dual-gate capability & build registry for Wave 28 Batch II (M28-FE-001).
 *
 * Guarantees (HTTP.md §1 / G-DOC):
 * - Default/production/J4 builds keep `__W28_AGENT_BUILD__ === false` and make ZERO HTTP probes.
 * - Mutually exclusive with J4 `memoryBuild`.
 * - Watch relay build gate always depends on agent build gate (forced `false` in Batch II).
 */

import { memoryBuild } from '../review/availability';
import {
  AUDIT_MAX_CLAUSES,
  isAuditCapabilities,
  PREPARE_MAX_SLOTS,
  validateCapabilities,
  type AgentApiTransport,
  type AgentCapabilities,
  type AgentTaskKind,
  type AuditCapabilities,
} from './api';

declare const __W28_AGENT_BUILD__: boolean | undefined;
declare const __W28_WATCH_RELAY_BUILD__: boolean | undefined;
declare const __W29_AUDIT_BUILD__: boolean | undefined;

export function isW28BuildEnabled(overrideFlag?: boolean): boolean {
  if (memoryBuild) return false;
  if (typeof overrideFlag === 'boolean') return overrideFlag;
  return typeof __W28_AGENT_BUILD__ !== 'undefined' && __W28_AGENT_BUILD__ === true;
}

export function isW29AuditBuildEnabled(
  overrideAgentFlag?: boolean,
  overrideAuditFlag?: boolean,
): boolean {
  if (!isW28BuildEnabled(overrideAgentFlag)) return false;
  if (typeof overrideAuditFlag === 'boolean') return overrideAuditFlag;
  return typeof __W29_AUDIT_BUILD__ !== 'undefined' && __W29_AUDIT_BUILD__ === true;
}

export type AuditCapabilityProbeResult =
  | { available: true; capabilities: AuditCapabilities }
  | { available: false; reason: 'build_disabled' | 'no_transport' | 'unavailable' | 'mismatch' | 'audit_not_enabled' };

export async function probeAuditCapabilities(
  api: unknown,
  signal?: AbortSignal,
  options?: { agentBuildEnabled?: boolean; auditBuildEnabled?: boolean },
): Promise<AuditCapabilityProbeResult> {
  if (!isW29AuditBuildEnabled(options?.agentBuildEnabled, options?.auditBuildEnabled)) {
    return { available: false, reason: 'build_disabled' };
  }
  const base = await probeAgentCapabilities(api, signal, {
    buildEnabled: isW28BuildEnabled(options?.agentBuildEnabled),
  });
  if (!base.available) {
    return base;
  }
  if (!isAuditCapabilities(base.capabilities)) {
    return { available: false, reason: 'audit_not_enabled' };
  }
  return { available: true, capabilities: base.capabilities };
}

export interface ClientAgentTaskDescriptor {
  readonly kind: AgentTaskKind;
  readonly requiredVersion: 'w28.1' | 'w29.1';
  readonly maxSlots: number;
}

export const CLIENT_AGENT_TASK_DESCRIPTORS: Readonly<Record<AgentTaskKind, ClientAgentTaskDescriptor>> =
  Object.freeze({
    prepare: Object.freeze({
      kind: 'prepare',
      requiredVersion: 'w28.1',
      maxSlots: PREPARE_MAX_SLOTS,
    }),
    audit: Object.freeze({
      kind: 'audit',
      requiredVersion: 'w29.1',
      maxSlots: AUDIT_MAX_CLAUSES,
    }),
  });

export function getClientTaskDescriptor(kind: AgentTaskKind): ClientAgentTaskDescriptor {
  return CLIENT_AGENT_TASK_DESCRIPTORS[kind];
}

export function isClientTaskAvailable(
  kind: AgentTaskKind,
  capabilities: AgentCapabilities | null | undefined,
  options?: { agentBuildEnabled?: boolean; auditBuildEnabled?: boolean },
): boolean {
  if (!capabilities) return false;
  if (!isW28BuildEnabled(options?.agentBuildEnabled)) return false;
  if (kind === 'prepare') {
    return (
      (capabilities.version === 'w28.1' || capabilities.version === 'w29.1') &&
      capabilities.prepare === true &&
      capabilities.max_topics === PREPARE_MAX_SLOTS
    );
  }
  return (
    isW29AuditBuildEnabled(options?.agentBuildEnabled, options?.auditBuildEnabled) &&
    isAuditCapabilities(capabilities)
  );
}

export type AgentWorkspaceViewId = 'prepare' | 'audit';

export function getRegisteredAgentViews(
  capabilities: AgentCapabilities,
  options?: { agentBuildEnabled?: boolean; auditBuildEnabled?: boolean },
): AgentWorkspaceViewId[] {
  if (!isW28BuildEnabled(options?.agentBuildEnabled)) {
    return [];
  }
  const views: AgentWorkspaceViewId[] = ['prepare'];
  if (
    isW29AuditBuildEnabled(options?.agentBuildEnabled, options?.auditBuildEnabled) &&
    isAuditCapabilities(capabilities)
  ) {
    views.push('audit');
  }
  return views;
}

export function isW28WatchRelayEnabled(
  overrideAgentFlag?: boolean,
  overrideRelayFlag?: boolean,
): boolean {
  if (!isW28BuildEnabled(overrideAgentFlag)) return false;
  if (typeof overrideRelayFlag === 'boolean') return overrideRelayFlag;
  return typeof __W28_WATCH_RELAY_BUILD__ !== 'undefined' && __W28_WATCH_RELAY_BUILD__ === true;
}

export type CapabilityProbeResult =
  | { available: true; capabilities: AgentCapabilities }
  | { available: false; reason: 'build_disabled' | 'no_transport' | 'unavailable' | 'mismatch' };

export function hasAgentTransport(candidate: unknown): candidate is AgentApiTransport {
  if (typeof candidate !== 'object' || candidate === null) return false;
  const obj = candidate as Record<string, unknown>;
  return (
    typeof obj.getAgentCapabilities === 'function' &&
    typeof obj.createAgentTask === 'function' &&
    typeof obj.submitAgentCandidates === 'function' &&
    typeof obj.getAgentTaskStatus === 'function' &&
    typeof obj.resumeAgentTask === 'function' &&
    typeof obj.cancelAgentTask === 'function' &&
    typeof obj.releaseAgentTask === 'function'
  );
}

export async function probeAgentCapabilities(
  api: unknown,
  signal?: AbortSignal,
  options?: { buildEnabled?: boolean },
): Promise<CapabilityProbeResult> {
  if (!isW28BuildEnabled(options?.buildEnabled)) {
    return { available: false, reason: 'build_disabled' };
  }
  if (!hasAgentTransport(api)) {
    return { available: false, reason: 'no_transport' };
  }
  try {
    const raw = await api.getAgentCapabilities(signal);
    if (signal?.aborted) {
      return { available: false, reason: 'unavailable' };
    }
    const capabilities = validateCapabilities(raw);
    return { available: true, capabilities };
  } catch {
    return { available: false, reason: 'mismatch' };
  }
}
