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
  HANDOFF_MAX_ITEMS,
  isAuditCapabilities,
  isHandoffCapabilities,
  isLineageCapabilities,
  isValidationCapabilities,
  LINEAGE_MAX_SLOTS,
  PREPARE_MAX_SLOTS,
  validateCapabilities,
  VALIDATION_MAX_CASES,
  type AgentApiTransport,
  type AgentCapabilities,
  type AgentTaskKind,
  type AuditCapabilities,
  type HandoffCapabilities,
  type LineageCapabilities,
  type ValidationCapabilities,
} from './api';

declare const __W28_AGENT_BUILD__: boolean | undefined;
declare const __W28_WATCH_RELAY_BUILD__: boolean | undefined;
declare const __W29_AUDIT_BUILD__: boolean | undefined;
declare const __W30_LINEAGE_BUILD__: boolean | undefined;
declare const __W31_VALIDATION_BUILD__: boolean | undefined;
declare const __W31_LOCAL_FILES_BUILD__: boolean | undefined;
declare const __W32_HANDOFF_BUILD__: boolean | undefined;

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

export function isW30LineageBuildEnabled(
  overrideAgentFlag?: boolean,
  overrideAuditFlag?: boolean,
  overrideLineageFlag?: boolean,
): boolean {
  if (memoryBuild) return false;
  if (!isW29AuditBuildEnabled(overrideAgentFlag, overrideAuditFlag)) return false;
  if (typeof overrideLineageFlag === 'boolean') return overrideLineageFlag;
  return typeof __W30_LINEAGE_BUILD__ !== 'undefined' && __W30_LINEAGE_BUILD__ === true;
}

export function isW31ValidationBuildEnabled(
  overrideAgentFlag?: boolean,
  overrideAuditFlag?: boolean,
  overrideLineageFlag?: boolean,
  overrideValidationFlag?: boolean,
): boolean {
  if (memoryBuild) return false;
  if (!isW30LineageBuildEnabled(overrideAgentFlag, overrideAuditFlag, overrideLineageFlag)) {
    return false;
  }
  if (typeof overrideValidationFlag === 'boolean') return overrideValidationFlag;
  return typeof __W31_VALIDATION_BUILD__ !== 'undefined' && __W31_VALIDATION_BUILD__ === true;
}

export function isW31LocalFilesBuildEnabled(
  overrideAgentFlag?: boolean,
  overrideAuditFlag?: boolean,
  overrideLineageFlag?: boolean,
  overrideValidationFlag?: boolean,
  overrideLocalFilesFlag?: boolean,
): boolean {
  if (memoryBuild) return false;
  if (
    !isW31ValidationBuildEnabled(
      overrideAgentFlag,
      overrideAuditFlag,
      overrideLineageFlag,
      overrideValidationFlag,
    )
  ) {
    return false;
  }
  if (typeof overrideLocalFilesFlag === 'boolean') return overrideLocalFilesFlag;
  return typeof __W31_LOCAL_FILES_BUILD__ !== 'undefined' && __W31_LOCAL_FILES_BUILD__ === true;
}

export function isW32HandoffBuildEnabled(
  overrideAgentFlag?: boolean,
  overrideAuditFlag?: boolean,
  overrideLineageFlag?: boolean,
  overrideValidationFlag?: boolean,
  overrideHandoffFlag?: boolean,
): boolean {
  if (memoryBuild) return false;
  if (
    !isW31ValidationBuildEnabled(
      overrideAgentFlag,
      overrideAuditFlag,
      overrideLineageFlag,
      overrideValidationFlag,
    )
  ) {
    return false;
  }
  if (typeof overrideHandoffFlag === 'boolean') return overrideHandoffFlag;
  return typeof __W32_HANDOFF_BUILD__ !== 'undefined' && __W32_HANDOFF_BUILD__ === true;
}

export type HandoffCapabilityProbeResult =
  | { available: true; capabilities: HandoffCapabilities }
  | {
      available: false;
      reason:
        | 'build_disabled'
        | 'no_transport'
        | 'unavailable'
        | 'mismatch'
        | 'handoff_not_enabled';
    };

export async function probeHandoffCapabilities(
  api: unknown,
  signal?: AbortSignal,
  options?: {
    agentBuildEnabled?: boolean;
    auditBuildEnabled?: boolean;
    lineageBuildEnabled?: boolean;
    validationBuildEnabled?: boolean;
    handoffBuildEnabled?: boolean;
  },
): Promise<HandoffCapabilityProbeResult> {
  if (
    !isW32HandoffBuildEnabled(
      options?.agentBuildEnabled,
      options?.auditBuildEnabled,
      options?.lineageBuildEnabled,
      options?.validationBuildEnabled,
      options?.handoffBuildEnabled,
    )
  ) {
    return { available: false, reason: 'build_disabled' };
  }
  const base = await probeAgentCapabilities(api, signal, {
    buildEnabled: isW28BuildEnabled(options?.agentBuildEnabled),
  });
  if (!base.available) {
    return base;
  }
  if (!isHandoffCapabilities(base.capabilities)) {
    return { available: false, reason: 'handoff_not_enabled' };
  }
  return { available: true, capabilities: base.capabilities };
}

export type AuditCapabilityProbeResult =
  | { available: true; capabilities: AuditCapabilities }
  | { available: false; reason: 'build_disabled' | 'no_transport' | 'unavailable' | 'mismatch' | 'audit_not_enabled' };

export type LineageCapabilityProbeResult =
  | { available: true; capabilities: LineageCapabilities }
  | {
      available: false;
      reason: 'build_disabled' | 'no_transport' | 'unavailable' | 'mismatch' | 'lineage_not_enabled';
    };

export type ValidationCapabilityProbeResult =
  | { available: true; capabilities: ValidationCapabilities }
  | {
      available: false;
      reason:
        | 'build_disabled'
        | 'no_transport'
        | 'unavailable'
        | 'mismatch'
        | 'validation_not_enabled';
    };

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

export async function probeLineageCapabilities(
  api: unknown,
  signal?: AbortSignal,
  options?: {
    agentBuildEnabled?: boolean;
    auditBuildEnabled?: boolean;
    lineageBuildEnabled?: boolean;
  },
): Promise<LineageCapabilityProbeResult> {
  if (
    !isW30LineageBuildEnabled(
      options?.agentBuildEnabled,
      options?.auditBuildEnabled,
      options?.lineageBuildEnabled,
    )
  ) {
    return { available: false, reason: 'build_disabled' };
  }
  const base = await probeAgentCapabilities(api, signal, {
    buildEnabled: isW28BuildEnabled(options?.agentBuildEnabled),
  });
  if (!base.available) {
    return base;
  }
  if (!isLineageCapabilities(base.capabilities)) {
    return { available: false, reason: 'lineage_not_enabled' };
  }
  return { available: true, capabilities: base.capabilities };
}

export async function probeValidationCapabilities(
  api: unknown,
  signal?: AbortSignal,
  options?: {
    agentBuildEnabled?: boolean;
    auditBuildEnabled?: boolean;
    lineageBuildEnabled?: boolean;
    validationBuildEnabled?: boolean;
  },
): Promise<ValidationCapabilityProbeResult> {
  if (
    !isW31ValidationBuildEnabled(
      options?.agentBuildEnabled,
      options?.auditBuildEnabled,
      options?.lineageBuildEnabled,
      options?.validationBuildEnabled,
    )
  ) {
    return { available: false, reason: 'build_disabled' };
  }
  const base = await probeAgentCapabilities(api, signal, {
    buildEnabled: isW28BuildEnabled(options?.agentBuildEnabled),
  });
  if (!base.available) {
    return base;
  }
  if (!isValidationCapabilities(base.capabilities)) {
    return { available: false, reason: 'validation_not_enabled' };
  }
  return { available: true, capabilities: base.capabilities };
}

export function isClientCoachAvailable(
  capabilities: AgentCapabilities | null | undefined,
  options?: {
    agentBuildEnabled?: boolean;
    auditBuildEnabled?: boolean;
    lineageBuildEnabled?: boolean;
  },
): boolean {
  if (!capabilities) return false;
  if (
    !isW30LineageBuildEnabled(
      options?.agentBuildEnabled,
      options?.auditBuildEnabled,
      options?.lineageBuildEnabled,
    )
  ) {
    return false;
  }
  return isLineageCapabilities(capabilities);
}

export interface ClientAgentTaskDescriptor {
  readonly kind: AgentTaskKind;
  readonly requiredVersion: 'w28.1' | 'w29.1' | 'w30.1' | 'w31.1' | 'w32.1';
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
    lineage: Object.freeze({
      kind: 'lineage',
      requiredVersion: 'w30.1',
      maxSlots: LINEAGE_MAX_SLOTS,
    }),
    validation: Object.freeze({
      kind: 'validation',
      requiredVersion: 'w31.1',
      maxSlots: VALIDATION_MAX_CASES,
    }),
    handoff: Object.freeze({
      kind: 'handoff',
      requiredVersion: 'w32.1',
      maxSlots: HANDOFF_MAX_ITEMS,
    }),
  });

export function getClientTaskDescriptor(kind: AgentTaskKind): ClientAgentTaskDescriptor {
  return CLIENT_AGENT_TASK_DESCRIPTORS[kind];
}

export function isClientTaskAvailable(
  kind: AgentTaskKind,
  capabilities: AgentCapabilities | null | undefined,
  options?: {
    agentBuildEnabled?: boolean;
    auditBuildEnabled?: boolean;
    lineageBuildEnabled?: boolean;
    validationBuildEnabled?: boolean;
    handoffBuildEnabled?: boolean;
  },
): boolean {
  if (!capabilities) return false;
  if (!isW28BuildEnabled(options?.agentBuildEnabled)) return false;
  if (kind === 'prepare') {
    return (
      (capabilities.version === 'w28.1' ||
        capabilities.version === 'w29.1' ||
        capabilities.version === 'w30.1' ||
        capabilities.version === 'w31.1' ||
        capabilities.version === 'w32.1') &&
      capabilities.prepare === true &&
      capabilities.max_topics === PREPARE_MAX_SLOTS
    );
  }
  if (kind === 'audit') {
    return (
      isW29AuditBuildEnabled(options?.agentBuildEnabled, options?.auditBuildEnabled) &&
      isAuditCapabilities(capabilities)
    );
  }
  if (kind === 'lineage') {
    return (
      isW30LineageBuildEnabled(
        options?.agentBuildEnabled,
        options?.auditBuildEnabled,
        options?.lineageBuildEnabled,
      ) && isLineageCapabilities(capabilities)
    );
  }
  if (kind === 'validation') {
    return (
      isW31ValidationBuildEnabled(
        options?.agentBuildEnabled,
        options?.auditBuildEnabled,
        options?.lineageBuildEnabled,
        options?.validationBuildEnabled,
      ) && isValidationCapabilities(capabilities)
    );
  }
  if (kind === 'handoff') {
    return (
      isW32HandoffBuildEnabled(
        options?.agentBuildEnabled,
        options?.auditBuildEnabled,
        options?.lineageBuildEnabled,
        options?.validationBuildEnabled,
        options?.handoffBuildEnabled,
      ) && isHandoffCapabilities(capabilities)
    );
  }
  return false;
}

export type AgentWorkspaceViewId =
  | 'prepare'
  | 'audit'
  | 'history-line'
  | 'coach'
  | 'checks'
  | 'impact'
  | 'handoff';

export function getRegisteredAgentViews(
  capabilities: AgentCapabilities,
  options?: {
    agentBuildEnabled?: boolean;
    auditBuildEnabled?: boolean;
    lineageBuildEnabled?: boolean;
    validationBuildEnabled?: boolean;
    handoffBuildEnabled?: boolean;
  },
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
  if (isClientTaskAvailable('lineage', capabilities, options)) {
    views.push('history-line');
  }
  if (isClientCoachAvailable(capabilities, options)) {
    views.push('coach');
  }
  if (isClientTaskAvailable('validation', capabilities, options)) {
    views.push('checks', 'impact');
  }
  if (isClientTaskAvailable('handoff', capabilities, options)) {
    views.push('handoff');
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
