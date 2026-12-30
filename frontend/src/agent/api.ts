/**
 * Strict runtime validators & recovery mapping for Wave 28 `/api/v1/agent/*` (M28-FE-001).
 *
 * Matches `planning/ccr/CCR-035/openapi.json` field-by-field — never trusts TS assertions.
 */

import { ApiClientError } from '../services/apiClient';

export const AGENT_PROTOCOL_VERSION = 'w28.1';
export const AUDIT_PROTOCOL_VERSION = 'w29.1';
export const LINEAGE_PROTOCOL_VERSION = 'w30.1';
export const PREPARE_MAX_SLOTS = 6;
export const AUDIT_MAX_CLAUSES = 120;
export const AUDIT_MAX_WEAK_CLUES = 3;
export const LINEAGE_MAX_MEETINGS = 8;
export const LINEAGE_MAX_SLOTS = 64;
export const LINEAGE_MAX_REFS = 16;
const LINEAGE_MAX_ROW = 5999;
const HEX32_RE = /^[a-f0-9]{32}$/;
const HEX64_RE = /^[a-f0-9]{64}$/;
const LINEAGE_ID_RE = /^[A-Za-z0-9_-]{1,128}$/;
const MAX_GENERATION = 2_147_483_647;

export type AgentTaskKind = 'prepare' | 'audit' | 'lineage';
export type AgentCategory = 'disagreement' | 'pending' | 'revisit' | 'recap';
export type AgentTerminalState = 'DONE' | 'CANCELLED' | 'FAILED' | 'EXPIRED' | 'STALE';
export type AuditVerdict = 'verified' | 'insufficient' | 'conflict';
export type AuditDimension = 'subject' | 'action' | 'condition' | 'metric' | 'polarity' | 'sequence';
export type AuditResumeAction = 'reselect' | 'keep_pending' | 'cancel';
export type LineageStatus = 'active' | 'superseded' | 'withdrawn' | 'ambiguous' | 'conflict';
export type LineageResumeAction = 'reselect' | 'keep_pending' | 'cancel';

export interface AgentCapabilities {
  version: 'w28.1' | 'w29.1' | 'w30.1';
  prepare: true;
  watch: true;
  max_topics: 6;
  audit?: true;
  audit_max_clauses?: 120;
  audit_max_weak_clues?: 3;
  lineage?: true;
  coach?: true;
  lineage_max_meetings?: 8;
  lineage_max_slots?: 64;
}

export interface AuditCapabilities extends AgentCapabilities {
  version: 'w29.1' | 'w30.1';
  audit: true;
  audit_max_clauses: 120;
  audit_max_weak_clues: 3;
}

export interface LineageCapabilities extends AuditCapabilities {
  version: 'w30.1';
  lineage: true;
  coach: true;
  lineage_max_meetings: 8;
  lineage_max_slots: 64;
}

export interface LineageCreateRequest {
  request_id: string;
  kind: 'lineage';
  generation: number;
  scope: {
    current: { meeting_id: string; offset: number };
    prior: Array<{ meeting_id: string; offset: number }>;
    topic: string;
  };
  snapshot: string;
}

export interface LineageCandidateRef {
  meeting_id: string;
  row: number;
  utterance_id: string;
}

export interface LineageCandidateItem {
  slot: number;
  status: LineageStatus;
  refs: LineageCandidateRef[];
  has_unverified_premise: boolean;
  same_name_distinct_object: boolean;
}

export interface LineageCandidatesRequest {
  generation: number;
  snapshot: string;
  items: LineageCandidateItem[];
}

export interface LineageResumeRequest {
  generation: number;
  snapshot: string;
  pause_id: string;
  action: LineageResumeAction;
}

export type LineageResumedResponse =
  | {
      task_id: string;
      generation: number;
      state: 'DONE';
      action: 'keep_pending';
      pending_slots: number[];
    }
  | {
      task_id: string;
      generation: number;
      state: 'CANCELLED';
      action: 'reselect' | 'cancel';
      pending_slots: [];
    };

export interface AuditCreateRequest {
  request_id: string;
  kind: 'audit';
  generation: number;
  scope: {
    kb_id: string;
    old_doc: { doc_id: string; version: string };
    meeting: { meeting_id: string; offset: number };
    new_doc: { doc_id: string; version: string };
  };
  snapshot: string;
}

export interface AuditCandidateItem {
  slot: number;
  verdict: AuditVerdict;
  dimensions: AuditDimension[];
  old_refs: Array<{ doc_id: string; chunk_id: string }>;
  meeting_refs: Array<{ row: number; utterance_id: string }>;
  new_refs: Array<{ doc_id: string; chunk_id: string }>;
  weak_clue_count: number;
  gap_codes: string[];
}

export interface AuditCandidatesRequest {
  generation: number;
  snapshot: string;
  items: AuditCandidateItem[];
}

export interface AuditResumeRequest {
  generation: number;
  snapshot: string;
  pause_id: string;
  action: AuditResumeAction;
}

export type AuditResumedResponse =
  | {
      task_id: string;
      generation: number;
      state: 'DONE';
      action: 'keep_pending';
      pending_slots: number[];
    }
  | {
      task_id: string;
      generation: number;
      state: 'CANCELLED';
      action: 'reselect' | 'cancel';
      pending_slots: [];
    };

export interface AgentCreateRequest {
  request_id: string;
  kind: 'prepare';
  generation: number;
  scope: {
    meeting_id: string;
    offset: number;
  };
  snapshot: string;
}

export interface AgentCreatedResponse {
  task_id: string;
  generation: number;
  state: 'RUNNING';
  snapshot: string;
}

export interface AgentCandidateItem {
  slot: number;
  category: AgentCategory;
  refs: Array<{ row: number; utterance_id: string }>;
}

export interface AgentCandidatesRequest {
  generation: number;
  snapshot: string;
  items: AgentCandidateItem[];
}

export interface AgentSubmittedResponse {
  task_id: string;
  generation: number;
  state: 'WAITING_INPUT' | 'DONE';
}

export type AgentStatusResponse =
  | {
      task_id: string;
      generation: number;
      state: 'RUNNING';
    }
  | {
      task_id: string;
      generation: number;
      state: 'WAITING_INPUT';
      pause_id: string;
      remaining_ms: number;
      slots: number[];
    }
  | {
      task_id: string;
      generation: number;
      state: AgentTerminalState;
    };

export interface AgentResumeRequest {
  generation: number;
  snapshot: string;
  pause_id: string;
  selected_slots: number[];
}

export type AgentResumedResponse =
  | {
      task_id: string;
      generation: number;
      state: 'DONE';
      selected_slots: number[];
    }
  | {
      task_id: string;
      generation: number;
      state: 'CANCELLED';
      selected_slots: [];
    };

export interface AgentTerminalResponse {
  task_id: string;
  generation: number;
  state: AgentTerminalState;
}

export interface AgentReleasedResponse {
  released: true;
}

export interface AgentApiTransport {
  getAgentCapabilities(signal?: AbortSignal): Promise<AgentCapabilities>;
  createAgentTask(
    sessionId: string,
    payload: AgentCreateRequest,
    signal?: AbortSignal,
  ): Promise<AgentCreatedResponse>;
  submitAgentCandidates(
    sessionId: string,
    taskId: string,
    payload: AgentCandidatesRequest,
    signal?: AbortSignal,
  ): Promise<AgentSubmittedResponse>;
  getAgentTaskStatus(
    sessionId: string,
    taskId: string,
    generation: number,
    signal?: AbortSignal,
  ): Promise<AgentStatusResponse>;
  resumeAgentTask(
    sessionId: string,
    taskId: string,
    payload: AgentResumeRequest,
    signal?: AbortSignal,
  ): Promise<AgentResumedResponse>;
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

const TERMINAL_STATES = new Set<string>(['DONE', 'CANCELLED', 'FAILED', 'EXPIRED', 'STALE']);
const LINEAGE_STATUSES = new Set<string>(['active', 'superseded', 'withdrawn', 'ambiguous', 'conflict']);

function isPlainObject(raw: unknown): raw is Record<string, unknown> {
  return typeof raw === 'object' && raw !== null && !Array.isArray(raw);
}

function hasExactKeys(obj: Record<string, unknown>, keys: string[]): boolean {
  const actual = Object.keys(obj);
  if (actual.length !== keys.length) return false;
  return keys.every((k) => Object.prototype.hasOwnProperty.call(obj, k));
}

function isValidGen(val: unknown): val is number {
  return typeof val === 'number' && Number.isInteger(val) && val >= 1 && val <= MAX_GENERATION;
}

function isValidHex32(val: unknown): val is string {
  return typeof val === 'string' && HEX32_RE.test(val);
}

function isValidHex64(val: unknown): val is string {
  return typeof val === 'string' && HEX64_RE.test(val);
}

function isValidSlotArray(
  val: unknown,
  minLen: number,
  maxLen: number,
  maxSlot: number = 6,
): val is number[] {
  if (!Array.isArray(val) || val.length < minLen || val.length > maxLen) return false;
  const seen = new Set<number>();
  for (let i = 0; i < val.length; i += 1) {
    const s = val[i];
    if (typeof s !== 'number' || !Number.isInteger(s) || s < 1 || s > maxSlot) return false;
    if (seen.has(s)) return false;
    if (i > 0 && s <= (val[i - 1] as number)) return false;
    seen.add(s);
  }
  return true;
}

export class AgentContractError extends Error {
  constructor() {
    super('服务端返回了不符合契约的响应');
    this.name = 'AgentContractError';
  }
}

export function validateCapabilities(raw: unknown): AgentCapabilities {
  if (!isPlainObject(raw)) {
    throw new AgentContractError();
  }
  if (
    raw.version === AGENT_PROTOCOL_VERSION &&
    hasExactKeys(raw, ['version', 'prepare', 'watch', 'max_topics']) &&
    raw.prepare === true &&
    raw.watch === true &&
    raw.max_topics === 6
  ) {
    return {
      version: 'w28.1',
      prepare: true,
      watch: true,
      max_topics: 6,
    };
  }
  if (
    raw.version === AUDIT_PROTOCOL_VERSION &&
    hasExactKeys(raw, [
      'version',
      'prepare',
      'watch',
      'max_topics',
      'audit',
      'audit_max_clauses',
      'audit_max_weak_clues',
    ]) &&
    raw.prepare === true &&
    raw.watch === true &&
    raw.max_topics === 6 &&
    raw.audit === true &&
    raw.audit_max_clauses === AUDIT_MAX_CLAUSES &&
    raw.audit_max_weak_clues === AUDIT_MAX_WEAK_CLUES
  ) {
    return {
      version: 'w29.1',
      prepare: true,
      watch: true,
      max_topics: 6,
      audit: true,
      audit_max_clauses: 120,
      audit_max_weak_clues: 3,
    };
  }
  if (
    raw.version === LINEAGE_PROTOCOL_VERSION &&
    hasExactKeys(raw, [
      'version',
      'prepare',
      'watch',
      'max_topics',
      'audit',
      'audit_max_clauses',
      'audit_max_weak_clues',
      'lineage',
      'coach',
      'lineage_max_meetings',
      'lineage_max_slots',
    ]) &&
    raw.prepare === true &&
    raw.watch === true &&
    raw.max_topics === 6 &&
    raw.audit === true &&
    raw.audit_max_clauses === AUDIT_MAX_CLAUSES &&
    raw.audit_max_weak_clues === AUDIT_MAX_WEAK_CLUES &&
    raw.lineage === true &&
    raw.coach === true &&
    raw.lineage_max_meetings === LINEAGE_MAX_MEETINGS &&
    raw.lineage_max_slots === LINEAGE_MAX_SLOTS
  ) {
    return {
      version: 'w30.1',
      prepare: true,
      watch: true,
      max_topics: 6,
      audit: true,
      audit_max_clauses: 120,
      audit_max_weak_clues: 3,
      lineage: true,
      coach: true,
      lineage_max_meetings: 8,
      lineage_max_slots: 64,
    };
  }
  throw new AgentContractError();
}

export function isAuditCapabilities(cap: AgentCapabilities): cap is AuditCapabilities {
  return (
    (cap.version === AUDIT_PROTOCOL_VERSION || cap.version === LINEAGE_PROTOCOL_VERSION) &&
    cap.audit === true &&
    cap.audit_max_clauses === AUDIT_MAX_CLAUSES &&
    cap.audit_max_weak_clues === AUDIT_MAX_WEAK_CLUES
  );
}

export function isLineageCapabilities(cap: AgentCapabilities): cap is LineageCapabilities {
  return (
    cap.version === LINEAGE_PROTOCOL_VERSION &&
    isAuditCapabilities(cap) &&
    cap.lineage === true &&
    cap.coach === true &&
    cap.lineage_max_meetings === LINEAGE_MAX_MEETINGS &&
    cap.lineage_max_slots === LINEAGE_MAX_SLOTS
  );
}

export function validateLineageResumed(raw: unknown): LineageResumedResponse {
  if (
    !isPlainObject(raw) ||
    !hasExactKeys(raw, ['task_id', 'generation', 'state', 'action', 'pending_slots']) ||
    !isValidHex32(raw.task_id) ||
    !isValidGen(raw.generation) ||
    !Array.isArray(raw.pending_slots)
  ) {
    throw new AgentContractError();
  }
  if (raw.state === 'DONE' && raw.action === 'keep_pending') {
    if (!isValidSlotArray(raw.pending_slots, 1, LINEAGE_MAX_SLOTS, LINEAGE_MAX_SLOTS)) {
      throw new AgentContractError();
    }
    return {
      task_id: raw.task_id,
      generation: raw.generation,
      state: 'DONE',
      action: 'keep_pending',
      pending_slots: raw.pending_slots,
    };
  }
  if (
    raw.state === 'CANCELLED' &&
    (raw.action === 'reselect' || raw.action === 'cancel') &&
    raw.pending_slots.length === 0
  ) {
    return {
      task_id: raw.task_id,
      generation: raw.generation,
      state: 'CANCELLED',
      action: raw.action,
      pending_slots: [],
    };
  }
  throw new AgentContractError();
}

export function validateAuditResumed(raw: unknown): AuditResumedResponse {
  if (
    !isPlainObject(raw) ||
    !hasExactKeys(raw, ['task_id', 'generation', 'state', 'action', 'pending_slots']) ||
    !isValidHex32(raw.task_id) ||
    !isValidGen(raw.generation) ||
    !Array.isArray(raw.pending_slots)
  ) {
    throw new AgentContractError();
  }
  if (raw.state === 'DONE' && raw.action === 'keep_pending') {
    if (!isValidSlotArray(raw.pending_slots, 1, AUDIT_MAX_CLAUSES, AUDIT_MAX_CLAUSES)) {
      throw new AgentContractError();
    }
    return {
      task_id: raw.task_id,
      generation: raw.generation,
      state: 'DONE',
      action: 'keep_pending',
      pending_slots: raw.pending_slots,
    };
  }
  if (raw.state === 'CANCELLED' && (raw.action === 'reselect' || raw.action === 'cancel') && raw.pending_slots.length === 0) {
    return {
      task_id: raw.task_id,
      generation: raw.generation,
      state: 'CANCELLED',
      action: raw.action,
      pending_slots: [],
    };
  }
  throw new AgentContractError();
}

export function validateCreated(raw: unknown): AgentCreatedResponse {
  if (
    !isPlainObject(raw) ||
    !hasExactKeys(raw, ['task_id', 'generation', 'state', 'snapshot']) ||
    !isValidHex32(raw.task_id) ||
    !isValidGen(raw.generation) ||
    raw.state !== 'RUNNING' ||
    !isValidHex64(raw.snapshot)
  ) {
    throw new AgentContractError();
  }
  return {
    task_id: raw.task_id,
    generation: raw.generation,
    state: 'RUNNING',
    snapshot: raw.snapshot,
  };
}

export function validateSubmitted(raw: unknown): AgentSubmittedResponse {
  if (
    !isPlainObject(raw) ||
    !hasExactKeys(raw, ['task_id', 'generation', 'state']) ||
    !isValidHex32(raw.task_id) ||
    !isValidGen(raw.generation) ||
    (raw.state !== 'WAITING_INPUT' && raw.state !== 'DONE')
  ) {
    throw new AgentContractError();
  }
  return {
    task_id: raw.task_id,
    generation: raw.generation,
    state: raw.state,
  };
}

export function validateSlotArrayStrict(
  val: unknown,
  minLen: number,
  maxLen: number,
  maxSlot: number,
): number[] {
  if (!isValidSlotArray(val, minLen, maxLen, maxSlot)) {
    throw new AgentContractError();
  }
  return [...val];
}

export function areSlotArraysEqual(a: readonly number[], b: readonly number[]): boolean {
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i += 1) {
    if (a[i] !== b[i]) return false;
  }
  return true;
}

export function isSlotArraySubset(subset: readonly number[], superset: readonly number[]): boolean {
  const allowed = new Set<number>(superset);
  for (const s of subset) {
    if (!allowed.has(s)) return false;
  }
  return true;
}

function validateLineageCandidateItem(item: Record<string, unknown>): void {
  if (
    !hasExactKeys(item, [
      'slot',
      'status',
      'refs',
      'has_unverified_premise',
      'same_name_distinct_object',
    ]) ||
    typeof item.status !== 'string' ||
    !LINEAGE_STATUSES.has(item.status) ||
    typeof item.has_unverified_premise !== 'boolean' ||
    typeof item.same_name_distinct_object !== 'boolean' ||
    !Array.isArray(item.refs) ||
    item.refs.length < 1 ||
    item.refs.length > LINEAGE_MAX_REFS
  ) {
    throw new AgentContractError();
  }
  const seenRefs = new Set<string>();
  for (const ref of item.refs) {
    if (
      !isPlainObject(ref) ||
      !hasExactKeys(ref, ['meeting_id', 'row', 'utterance_id']) ||
      typeof ref.meeting_id !== 'string' ||
      !LINEAGE_ID_RE.test(ref.meeting_id) ||
      typeof ref.utterance_id !== 'string' ||
      !LINEAGE_ID_RE.test(ref.utterance_id) ||
      typeof ref.row !== 'number' ||
      !Number.isInteger(ref.row) ||
      ref.row < 0 ||
      ref.row > LINEAGE_MAX_ROW
    ) {
      throw new AgentContractError();
    }
    const key = `${ref.meeting_id}\0${ref.row}\0${ref.utterance_id}`;
    if (seenRefs.has(key)) {
      throw new AgentContractError();
    }
    seenRefs.add(key);
  }
}

export function extractValidatedCandidateSlots(
  kind: AgentTaskKind,
  items: unknown,
): number[] {
  if (!Array.isArray(items)) {
    throw new AgentContractError();
  }
  const maxSlots =
    kind === 'audit'
      ? AUDIT_MAX_CLAUSES
      : kind === 'lineage'
        ? LINEAGE_MAX_SLOTS
        : PREPARE_MAX_SLOTS;
  const minSlots = kind === 'prepare' ? 0 : 1;
  if (items.length < minSlots || items.length > maxSlots) {
    throw new AgentContractError();
  }
  const slots: number[] = [];
  for (let i = 0; i < items.length; i += 1) {
    const item = items[i];
    if (!isPlainObject(item)) {
      throw new AgentContractError();
    }
    const slot = item.slot;
    if (typeof slot !== 'number' || !Number.isInteger(slot) || slot !== i + 1) {
      throw new AgentContractError();
    }
    if (kind === 'lineage') {
      validateLineageCandidateItem(item);
    }
    slots.push(slot);
  }
  return slots;
}

export function validatePublicStatus(
  raw: unknown,
): Extract<AgentStatusResponse, { state: 'RUNNING' | AgentTerminalState }> {
  if (!isPlainObject(raw) || !isValidHex32(raw.task_id) || !isValidGen(raw.generation)) {
    throw new AgentContractError();
  }
  if (
    !hasExactKeys(raw, ['task_id', 'generation', 'state']) ||
    typeof raw.state !== 'string' ||
    (raw.state !== 'RUNNING' && !TERMINAL_STATES.has(raw.state))
  ) {
    throw new AgentContractError();
  }
  if (raw.state === 'RUNNING') {
    return { task_id: raw.task_id, generation: raw.generation, state: 'RUNNING' };
  }
  return {
    task_id: raw.task_id,
    generation: raw.generation,
    state: raw.state as AgentTerminalState,
  };
}

export function validateStatus(raw: unknown, kind: AgentTaskKind = 'prepare'): AgentStatusResponse {
  if (!isPlainObject(raw) || !isValidHex32(raw.task_id) || !isValidGen(raw.generation)) {
    throw new AgentContractError();
  }
  if (raw.state === 'WAITING_INPUT') {
    const maxSlot =
      kind === 'audit'
        ? AUDIT_MAX_CLAUSES
        : kind === 'lineage'
          ? LINEAGE_MAX_SLOTS
          : PREPARE_MAX_SLOTS;
    if (
      !hasExactKeys(raw, ['task_id', 'generation', 'state', 'pause_id', 'remaining_ms', 'slots']) ||
      !isValidHex32(raw.pause_id) ||
      typeof raw.remaining_ms !== 'number' ||
      !Number.isInteger(raw.remaining_ms) ||
      raw.remaining_ms < 1 ||
      raw.remaining_ms > 120_000 ||
      !isValidSlotArray(raw.slots, 1, maxSlot, maxSlot)
    ) {
      throw new AgentContractError();
    }
    return {
      task_id: raw.task_id,
      generation: raw.generation,
      state: 'WAITING_INPUT',
      pause_id: raw.pause_id,
      remaining_ms: raw.remaining_ms,
      slots: raw.slots,
    };
  }
  if (
    !hasExactKeys(raw, ['task_id', 'generation', 'state']) ||
    typeof raw.state !== 'string' ||
    (raw.state !== 'RUNNING' && !TERMINAL_STATES.has(raw.state))
  ) {
    throw new AgentContractError();
  }
  if (raw.state === 'RUNNING') {
    return { task_id: raw.task_id, generation: raw.generation, state: 'RUNNING' };
  }
  return {
    task_id: raw.task_id,
    generation: raw.generation,
    state: raw.state as AgentTerminalState,
  };
}

export function validateResumed(raw: unknown): AgentResumedResponse {
  if (
    !isPlainObject(raw) ||
    !hasExactKeys(raw, ['task_id', 'generation', 'state', 'selected_slots']) ||
    !isValidHex32(raw.task_id) ||
    !isValidGen(raw.generation)
  ) {
    throw new AgentContractError();
  }
  if (raw.state === 'DONE') {
    if (!isValidSlotArray(raw.selected_slots, 1, 6)) {
      throw new AgentContractError();
    }
    return {
      task_id: raw.task_id,
      generation: raw.generation,
      state: 'DONE',
      selected_slots: raw.selected_slots,
    };
  }
  if (raw.state === 'CANCELLED') {
    if (!isValidSlotArray(raw.selected_slots, 0, 0)) {
      throw new AgentContractError();
    }
    return {
      task_id: raw.task_id,
      generation: raw.generation,
      state: 'CANCELLED',
      selected_slots: [],
    };
  }
  throw new AgentContractError();
}

export function validateTerminal(raw: unknown): AgentTerminalResponse {
  if (
    !isPlainObject(raw) ||
    !hasExactKeys(raw, ['task_id', 'generation', 'state']) ||
    !isValidHex32(raw.task_id) ||
    !isValidGen(raw.generation) ||
    typeof raw.state !== 'string' ||
    !TERMINAL_STATES.has(raw.state)
  ) {
    throw new AgentContractError();
  }
  return {
    task_id: raw.task_id,
    generation: raw.generation,
    state: raw.state as AgentTerminalState,
  };
}

export function validateReleased(raw: unknown): AgentReleasedResponse {
  if (!isPlainObject(raw) || !hasExactKeys(raw, ['released']) || raw.released !== true) {
    throw new AgentContractError();
  }
  return { released: true };
}

export type AgentRecoveryKind =
  | 'unauthorized'
  | 'not_found'
  | 'stale'
  | 'conflict'
  | 'expired'
  | 'too_large'
  | 'validation'
  | 'capacity'
  | 'unavailable'
  | 'timeout'
  | 'network'
  | 'invalid_response';

export interface AgentRecoveryAction {
  kind: AgentRecoveryKind;
  message: string;
  shouldDisable: boolean;
  shouldClearDraft: boolean;
}

export function classifyAgentError(err: unknown): AgentRecoveryAction {
  if (err instanceof AgentContractError) {
    return {
      kind: 'invalid_response',
      message: '服务响应格式异常，已暂停本次准备入口。',
      shouldDisable: true,
      shouldClearDraft: true,
    };
  }
  if (err instanceof ApiClientError) {
    switch (err.status) {
      case 401:
        return {
          kind: 'unauthorized',
          message: '本机令牌无效，已停用当前准备工作区。',
          shouldDisable: true,
          shouldClearDraft: true,
        };
      case 404:
        return {
          kind: 'not_found',
          message: '准备任务已不存在或已释放，请重新选择资料。',
          shouldDisable: false,
          shouldClearDraft: true,
        };
      case 409:
        if (err.code === 'AGENT_STALE') {
          return {
            kind: 'stale',
            message: '原资料已变化，已清空草稿，请重新选择。',
            shouldDisable: false,
            shouldClearDraft: true,
          };
        }
        return {
          kind: 'conflict',
          message: '任务状态或代次已变化，请重新发起准备。',
          shouldDisable: false,
          shouldClearDraft: true,
        };
      case 410:
        return {
          kind: 'expired',
          message: '确认等待已过期，未自动续期，请重新发起。',
          shouldDisable: false,
          shouldClearDraft: true,
        };
      case 413:
        return {
          kind: 'too_large',
          message: '请求或历史资料超出上限，请缩小范围。',
          shouldDisable: false,
          shouldClearDraft: true,
        };
      case 422:
        return {
          kind: 'validation',
          message: '提交内容未通过校验，未继续执行。',
          shouldDisable: false,
          shouldClearDraft: false,
        };
      case 429:
        return {
          kind: 'capacity',
          message: '当前准备槽位已满，请先取消已有任务后再试。',
          shouldDisable: false,
          shouldClearDraft: false,
        };
      case 503:
        return {
          kind: 'unavailable',
          message: '准备能力当前不可用，不影响正常开会。',
          shouldDisable: true,
          shouldClearDraft: true,
        };
      case 504:
        return {
          kind: 'timeout',
          message: '操作超时，已中止本次准备。',
          shouldDisable: false,
          shouldClearDraft: true,
        };
      case 0:
        return {
          kind: 'network',
          message: '连接已断开或响应不可读取，已中止本次准备。',
          shouldDisable: false,
          shouldClearDraft: true,
        };
      default:
        return {
          kind: 'invalid_response',
          message: '准备服务暂时不可用，不影响正常开会。',
          shouldDisable: false,
          shouldClearDraft: true,
        };
    }
  }
  return {
    kind: 'network',
    message: '准备请求失败，已中止本次操作。',
    shouldDisable: false,
    shouldClearDraft: true,
  };
}
