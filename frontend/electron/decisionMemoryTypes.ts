export type * from '../src/review/memory/contract';
import type { DecisionMemory, Change, Selection } from '../src/review/memory/contract';

export const actions = {
  confirm: '确认决定', revise: '修订', reconfirm: '重新确认', withdraw: '记录业务撤回',
  revoke: '撤销本人确认', forget: '删除整条记忆',
};
export const states = {
  current: '生效', stale: '待复核', withdrawn: '业务撤回', revoked: '本人已撤销',
  superseded: '被替代', archived: '仅剩历史',
};

function exact(x: unknown, fields: string[]): x is Record<string, unknown> {
  return !!x && typeof x === 'object' && !Array.isArray(x) &&
    Object.keys(x).length === fields.length && fields.every(k => Object.hasOwn(x, k));
}
function id(x: unknown) {
  return typeof x === 'string' && /^[a-zA-Z0-9_-]{1,128}$/.test(x);
}
function handle(x: unknown) {
  return typeof x === 'string' && /^[a-f0-9]{32}$/.test(x);
}
function field(x: unknown, min: number, max: number) {
  return typeof x === 'string' && x.length <= max * 2 && x.trim() === x &&
    [...x].length >= min && [...x].length <= max && !/[\p{Cc}\p{Cs}\u202a-\u202e\u2066-\u2069]/u.test(x);
}
function natural(x: unknown): x is number {
  return typeof x === 'number' && Number.isSafeInteger(x) && x >= 0;
}
export function validSelection(x: unknown): x is Selection {
  if (!exact(x, ['meeting_ids', 'topic'])) return false;
  const ids = x.meeting_ids;
  return Array.isArray(ids) && ids.length > 0 && ids.length <= 8 && new Set(ids).size === ids.length &&
    Array.from(ids).every((v, i) => id(v) && (i < 2 || ids[i - 1] < v)) && field(x.topic, ids.length > 1 ? 1 : 0, 60);
}

// Shared between the sandboxed preload bundle and the independent main-process check.
const pauseNewVersions = true;
export function allowed(method: keyof DecisionMemory, input: unknown): boolean {
  if (method === 'openCleanup') return input === undefined;
  if (method === 'list' && exact(input, ['selection', 'view'])) {
    return validSelection(input.selection) && (input.view === 'current' || input.view === 'history');
  }
  if (!input || typeof input !== 'object' || !('page_generation' in input) || !handle(input.page_generation)) return false;
  const fields = ['page_generation'];
  if (method === 'list') return exact(input, [...fields, 'next']) && 'next' in input && input.next === true;
  if (method === 'cancel' || method === 'checkResult') return exact(input, fields);
  if (method === 'detail') return exact(input, [...fields, 'decision_id']) && 'decision_id' in input && handle(input.decision_id);
  if (method !== 'requestChange' || !('action' in input) || typeof input.action !== 'string' || !Object.hasOwn(actions, input.action)) return false;
  fields.push('action');
  const change = input as Change;
  if (change.action !== 'forget' && change.action !== 'revoke') {
    if (pauseNewVersions) return false;
    fields.push('source', 'offsets', 'snapshot');
    const { source: s, offsets, snapshot } = change;
    if (!exact(s, ['meeting_id', 'utterance_id', 'start_cp', 'end_cp']) || !id(s.meeting_id) || !id(s.utterance_id) ||
      !natural(s.start_cp) || !natural(s.end_cp) || s.end_cp <= s.start_cp || s.end_cp > 600 || s.end_cp - s.start_cp > 240 ||
      !Array.isArray(offsets) || offsets.length < 1 || offsets.length > 8 ||
      !Array.from(offsets).every(n => natural(n) && n % 50 === 0) ||
      typeof snapshot !== 'string' || !/^[a-f0-9]{64}$/.test(snapshot)) return false;
  }
  if (change.action === 'confirm') {
    fields.push('labels');
    const l = change.labels;
    if (!exact(l, ['object_label', 'metric', 'scope']) || !field(l.object_label, 1, 60) || !field(l.metric, 1, 60) || !field(l.scope, 1, 120)) return false;
  } else {
    fields.push('target');
    const t = change.target;
    if (!exact(t, ['decision_id', 'revision', 'state', 'epoch']) || !handle(t.decision_id) ||
      !natural(t.revision) || t.revision < 1 || t.revision > 32 || typeof t.epoch !== 'string' ||
      !/^(0|[1-9][0-9]{0,18})$/.test(t.epoch) || typeof t.state !== 'string' || t.state === ('archived' as string) || !Object.hasOwn(states, t.state)) return false;
  }
  return exact(input, fields);
}
