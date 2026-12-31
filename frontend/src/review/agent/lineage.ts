/**
 * Wave 30 Batch III cross-meeting decision lineage engine (`M30-FE-002`).
 *
 * Strictly implements `planning/ccr/CCR-038/COACH_RULES.md §1`:
 * - Keeps `../decisions`, `../decisionPhrases`, `../model`, and `../sources` 100% read-only.
 * - Canonicalizes selected meetings by `(started_at_ms, meeting_id)` so all 6 permutations
 *   of 3 meetings produce identical ordering, statuses, and citations.
 * - Encodes `Speech.id` with fixed-width zero-padded `row` index:
 *   `JSON.stringify(['speech', meetingId, String(row).padStart(6, '0'), utteranceId])`
 *   so read-only `decisions.ts:329` sorts row `9` before row `10` at tied timestamps, then
 *   unwraps every reference back to real `(meeting_id, row, utterance_id)` via local `Map`.
 * - Pre-scans `(time, meetingId)` groups for `>= 2` `detached` qualifier utterances so
 *   read-only `decisions.ts:338` overwrite never silently drops qualifiers (`B-2`).
 * - Two-stage execution (iron law):
 *   Stage A resolves the full unfiltered selection (`topic = ''`) including cross-meeting
 *   proposals, anaphoric withdrawals, superseding, same-instant conflicts (`peers.size > 1`),
 *   reply-only/missing predecessors, and `(subject_key, scope_qualifier)` isolation.
 *   Stage B projects by normalized `topic` ONLY AFTER Stage A transitions complete, so
 *   narrowing keywords can never resurrect withdrawn/superseded proposals.
 * - Zero `localStorage` access, zero network calls, zero LLM calls, zero J4 reads/writes.
 */

import {
  LINEAGE_MAX_REFS,
  LINEAGE_MAX_SLOTS,
  type LineageCandidateItem,
  type LineageCandidateRef,
  type LineageStatus,
} from '../../agent/api';
import {
  normalizeLineageTopic,
  type LineageLoadedMeeting,
} from '../../agent/topicScope';
import { traceDecisions, type DecisionEvent } from '../decisions';
import { key, mentions, sentenceStatus } from '../decisionPhrases';
import type { Speech } from '../model';

export const J4_PAUSED_NOTICE = '受控预览期间已暂停新建决定版本，如需持久化请另行评审';

export type LineageUiState = 'current' | 'superseded' | 'withdrawn' | 'uncertain' | 'closed';

export interface LineageCatalogMeetingRef {
  id: string;
  started_at: string | null | undefined;
  ended_at?: string | null;
  status?: string;
  source_mode?: string;
  is_mock?: boolean;
  utterance_count?: number;
}

export interface LineageUtteranceSource {
  speechId: string;
  meetingId: string;
  meetingTitle: string;
  startedAt: string;
  startedAtMs: number;
  row: number;
  utteranceId: string;
  speakerId: string;
  speakerName: string;
  startMs: number;
  endMs: number;
  absTimeMs: number;
  text: string;
}

export interface LineageCitation {
  meeting_id: string;
  meeting_title: string;
  row: number;
  utterance_id: string;
  speaker_name: string;
  start_ms: number;
  end_ms: number;
  started_at: string;
  abs_time_ms: number;
  text: string;
}

export type LineageStepKind =
  | 'proposed'
  | 'decided'
  | 'changed'
  | 'withdrawn'
  | 'pending'
  | 'resolved'
  | 'reply_only'
  | 'conflict';

export interface LineageStepEvent {
  kind: LineageStepKind;
  meeting_id: string;
  meeting_title: string;
  row: number;
  utterance_id: string;
  speaker_name: string;
  abs_time_ms: number;
  start_ms: number;
  text: string;
}

export interface LineageTimelineEntry {
  id: string;
  slot: number;
  subjectKey: string;
  scopeQualifier: string;
  valueText: string;
  summary: string;
  status: LineageStatus;
  state: LineageUiState;
  caution: string | null;
  questionOnly: boolean;
  hasUnverifiedPremise: boolean;
  sameNameDistinctObject: boolean;
  hasDistinctScopeSiblings: boolean;
  multiDetachedAmbiguous: boolean;
  endedBy: LineageCitation | null;
  citations: LineageCitation[];
  events: LineageStepEvent[];
}

export interface LineageBuildResult {
  scopeKey: string;
  topicNormalized: string;
  selectedMeetingIds: string[];
  selectedMeetingCount: number;
  omittedMiddleMeetingIds: string[];
  omittedMiddleCount: number;
  middleMeetingsOmitted: boolean;
  selectionDisclosure: string;
  truncatedCount: number;
  entries: LineageTimelineEntry[];
  candidates: LineageCandidateItem[];
  allStageAEntries: LineageTimelineEntry[];
}

export interface BuildLineageOptions {
  selectedMeetings: readonly LineageLoadedMeeting[];
  topic?: string;
  catalogMeetings?: readonly LineageCatalogMeetingRef[];
  currentMeetingId?: string;
}

export interface LineageSessionSnapshot<TState> {
  generation: number;
  scopeKey: string;
  data: TState | null;
}

export interface LineageSessionGuard<TState = unknown> {
  getGeneration: () => number;
  getScopeKey: () => string;
  getData: () => TState | null;
  updateScope: (nextScopeKey: string) => number;
  commit: (generation: number, scopeKey: string, data: TState) => boolean;
  invalidate: () => number;
}

const STRICT_ISO_RE = /^(\d{4}-\d{2}-\d{2})T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|([+-])(\d{2}):(\d{2}))$/;
const LINEAGE_MAX_ROW = 5999;

const LEADING_SCOPE_QUALIFIERS: readonly string[] = [
  '本次秒杀',
  '秒杀活动',
  '大促活动',
  '全渠道',
  '非会员',
  '全量',
  '全部',
  '普通',
  '常规',
  '标准',
  '默认',
  '秒杀',
  '大促',
  '活动',
  '新客',
  '老客',
  '存量',
  '会员',
  '内测',
  '测试',
  '线上',
  '线下',
  '海外',
  '国内',
  'vip',
  'ios',
  'android',
  'app',
  'web',
  'pc',
  'h5',
];

const UNVERIFIED_PREMISE_RE =
  /如果|要是|万一|假设|假如|前提是?|除非|一旦|待确认|待审批|审批中|未获批|未确认|待定|若(?![干])/;

const QUESTION_CUE_RE =
  /(?:对吧|是吧|好吧|行吧)(?=[，,]|$)|是否|为何|为什么|能否|要不要|是不是|可不可以|能不能|会不会|谁来|何时|什么时候|怎么[办做样看]|如何|行不行|对不对|好不好|[吗呢么]$/;

const BLOCKED_OR_REJECTED_RE =
  /(?:审批|申请|审核|方案|领导|老板|上级)(?:没有|没|尚未|未)(?:通过|获批|批准|同意)|驳回|否决|暂缓|搁置|不执行|不生效|不作数|口误|说错了?|不同意|反对/;

const NEGATED_ACTION_RE =
  /^(?:未|没|没有|不|不再|并未|并没有)(?:做出|作出|做|再|去|把|将)?(?:决定|确认|确定|拍板|敲定|撤回|撤销|取消|作废|改|调整|变更)/;

const UNDECIDED_ENDING_RE =
  /(?:尚待|待定|待讨论|待确认|请确认|想确认|还在商量|待评估|不确定|没定|未定|未明确|未确认|没结论)$/;

const ANAPHORIC_WITHDRAW_RE =
  /^(?:我们|我|现在|正式|已经|已|刚刚|刚才|先)?(?:撤回|撤销|收回|废止|废除|作废)(?:掉)?(?:刚才|刚刚|之前|上次|上述|以上|上面的|前面|该|这|那|此|项|条|个|份|的|一版|上一版)*(?:决定|决议|方案|提议|提案|结论|安排|说法)?(?:了)?[。!！]?$|^(?:我们|我|现在|正式|已经|已|刚刚|刚才|先)?取消(?:掉)?(?:刚才|刚刚|之前|上次|上述|以上|上面的|前面|该|这|那|此|项|条|个|份|的|一版|上一版)*(?:决定|决议|方案|提议|提案|结论|规则|规定|约定)(?:了)?[。!！]?$|^(?:刚才|刚刚|之前|上次|上述|以上|上面的|该|这|那|此|项|条|个|的)*(?:决定|决议|方案|提议|提案|结论|安排|说法)(?:已|已经|正式|被|先)*(?:撤回|撤销|取消|收回|废止|废除|作废)(?:了)?[。!！]?$/;

const STRONG_WITHDRAW_RE =
  /^(?:我们|我|现在|正式|已经|已|刚刚|刚才|先)?(?:撤回|撤销|收回|废止|废除|作废)(?:掉)?[：:,，\s]*(.+)$|^(.+?)(?:已经|已|正式|被|先)?(?:撤回|撤销|作废|废止|废除|收回)(?:了)?$/;

const SCOPED_CANCEL_RE =
  /^(?:我们|我|现在|正式|已经|已|刚刚|刚才|先)?取消(?:掉)?[：:,，\s]*(.+(?:决定|决议|方案|提议|提案|结论|规则|规定|约定))$|^(.+(?:决定|决议|方案|提议|提案|结论|规则|规定|约定))(?:已经|已|正式|被|先)?取消(?:了)?$/;

function matchExplicitWithdrawalTarget(bare: string): string | null {
  const strong = STRONG_WITHDRAW_RE.exec(bare);
  if (strong) {
    return (strong[1] ?? strong[2] ?? '').trim();
  }
  const scopedCancel = SCOPED_CANCEL_RE.exec(bare);
  if (scopedCancel) {
    return (scopedCancel[1] ?? scopedCancel[2] ?? '').trim();
  }
  return null;
}

const PROPOSAL_RE =
  /^(?:(?:我们|我|大家|会议|团队|本次|今天|现在|先)\s*){0,2}(?:建议|提议|提案|拟定|拟将|暂定|计划将|计划把|打算|不妨|考虑)[：:,，\s]*(.+)$/;

const STANDALONE_CHANGE_RE =
  /^(?:我们|我|大家|现在|本次|今天)?(?:把|将)?(.*?)(?:更改为|调整为|变更为|修改为|改为|改成|改用|改到|调整到|修订为|变为|更新为|缩短至|延长至)\s*(.+)$/;

const EXPLICIT_DECISION_RE =
  /^(?:(?:我们|大家|会议|团队|项目组|本次会议|本次|现在|今天|这次)\s*){0,3}(?:(?:最终|一致|正式|已经|已|明确)\s*){0,2}(?:决定了?|决议|拍板|确定|确认|敲定|定案|定稿|定了)[：:,，\s]*(.+)$/;

const STANDALONE_REPLY_ONLY_RE =
  /^(?:(?:嗯+|啊+|哦+|好+|行+|对+|是的|同意|可以|没问题|按这个走|就这么办|就按这个|就按这样|照这个办|按此执行|我同意|赞成|确认了|ok|好的|行吧|可以的)[。!！,，\s]*)+$/i;

const VALUE_EXTRACT_RE =
  /(\d+(?:\.\d+)?\s*(?:(?:个)?(?:工作日|自然日|小时|分钟|毫秒|天|秒|周|年|月)|万元|元|%|折|次|条|份|张|件|笔|人|个|页|字|kb|mb|gb|ms|s))/i;

const EXPLICIT_ASSIGN_SPLIT_RE =
  /^(.+?)(?:确定为|决定为|约定为|设定为|设置为|统一为|定为|设为|定在|(?<![时期上下])限定为|(?<![时期上下])限为|改为|改成|调整为|修改为|变更为|更新为|[：:])\s*(.+)$/;

const FALLBACK_COPULA_SPLIT_RE =
  /^(.+?)(?:(?<![认行因作只但还可是不就改成人视称变互定设约统])为(?![了此啥何止难人主首准限])|(?<![提但还可是不就且若只总凡倒非即既纵便如要光单惟唯])是(?![否不的吗呢吧啊呀嘛]))\s*(.+)$/;

const BAD_COPULA_HEAD_RE =
  /(?:前提|因为|作为|认为|行为|是否|但是|还是|可是|不是|就是|只是|若是|要是|如果|假设)$|^(?:认|行|因|作|前|这|那|凡|若|要)$/;

const IMPLICIT_METRIC_RE =
  /^(.+?(?:付款时限|支付时限|超时时限|退款时限|锁库存时长|库存锁定时长|上限|下限|期限|阈值|时限|费用|额度|金额|次数|数量|价格|时长|超时))\s*([^，,。；;！？?!]+)$/;

const OBJECT_PREFIX_RE =
  /^(模块[A-Za-z0-9一二三四五六七八九十]+|[A-Za-z0-9]+端|渠道[A-Za-z0-9一二三四五六七八九十]+|商品订单|售后订单|退款订单|支付订单|预售订单|团购订单|秒杀订单|普通订单|常规订单|全量订单|全部订单|订单)[的：:\s]*/;

function parseStrictIsoMs(value: string | null | undefined): number {
  if (typeof value !== 'string') return NaN;
  const match = STRICT_ISO_RE.exec(value);
  if (!match) return NaN;
  const datePart = match[1]!;
  const day = new Date(`${datePart}T00:00:00.000Z`);
  if (!Number.isFinite(day.valueOf()) || !day.toISOString().startsWith(`${datePart}T`)) {
    return NaN;
  }
  if (match[2]) {
    const tzHours = Number(match[3]);
    const tzMinutes = Number(match[4]);
    if (tzHours > 23 || tzMinutes > 59) return NaN;
  }
  const ms = Date.parse(value);
  return Number.isFinite(ms) ? Math.trunc(ms) : NaN;
}

function compareFiniteMs(a: number, b: number): number {
  const aOk = Number.isFinite(a);
  const bOk = Number.isFinite(b);
  if (aOk && bOk) return a - b;
  if (aOk) return -1;
  if (bOk) return 1;
  return 0;
}

/**
 * Exact zero-padded `Speech.id` encoding required by `COACH_RULES.md §1.1` item 2 (`B-2`).
 * Guarantees `decisions.ts:329` sorts row `9` before row `10` at tied timestamps.
 */
export function encodeLineageSpeechId(meetingId: string, row: number, utteranceId: string): string {
  return JSON.stringify(['speech', meetingId, String(row).padStart(6, '0'), utteranceId]);
}

/** Mirrors `decisions.ts:301-314` for read-only multi-qualifier pre-scanning (`B-2`). */
export function isDetachedQualifierText(text: string): boolean {
  const part = text
    .normalize('NFKC')
    .replace(/^[。!！;；\s]+/, '')
    .split(/[。!?;\r\n]/, 1)[0]!
    .replace(/\s+/g, '');
  const fragment = part.replace(/^(?:但是?|不过|另外|其实|补充一下|更正一下|我),?/, '');
  if (
    /^(?:适用|针对|面向|仅面向|只是还需|还需(?:要)?审批)/.test(fragment) ||
    /^.{1,24}(?:除外|专享|例外|适用)$/.test(fragment) ||
    /^(?:审批|申请|审核|方案)(?:没有|没|尚未|未)(?:通过|获批|批准)$/.test(fragment) ||
    /^(?:刚才|刚刚|之前)?(?:我)?(?:回答|答复|说|答)错了?$/.test(fragment) ||
    /^(?:该|这个|这条|那个|那条|上述|以上|上面的|刚才的|这项)?(?:决定|结论|回答|答复|方案)(?:已|被)?(?:作废|撤回|撤销|失效|未通过|未生效|不生效|不执行|待确认)$/.test(
      fragment,
    ) ||
    /^(?:撤回|撤销|取消|收回|废止|废除)(?:该|这个|这条|那个|那条|上述|以上|上面的|刚才的|这项)?(?:答复|回答|结论|决定)$/.test(
      fragment,
    )
  ) {
    return true;
  }
  return (
    /^(?:仅|只(?:限|对|面向|适用)|限于|限在|除了|除外|不适用|不包括|不含|前提是|另需)/.test(
      fragment,
    ) ||
    /^(?:刚才|刚刚|前面)?(?:我)?(?:说错|口误)/.test(fragment) ||
    /^(?:这个|那个|这项|上述|此|该|刚才的|之前的|刚刚的)?(?:决定|方案)?(?:已|被)?(?:撤回|撤销|取消|收回|作废|废止|废除)(?:那个|这个|那条|这条|刚才的|前面的)?(?:决定|方案|说法)?了?$/.test(
      fragment,
    ) ||
    /^(?:对吧|是吧|对不对|对吗)$/.test(fragment)
  );
}

/**
 * Deterministic canonical key for atomic invalidation whenever primary meeting,
 * prior selection, or topic changes.
 */
export function deriveLineageScopeKey(
  currentMeetingId: string,
  priorMeetingIds: readonly string[],
  topic: string,
): string {
  const sortedPriors = [...new Set(priorMeetingIds)].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
  let normalizedTopic = '';
  try {
    normalizedTopic = normalizeLineageTopic(topic).normalized;
  } catch {
    normalizedTopic = topic.trim();
  }
  return JSON.stringify([currentMeetingId, sortedPriors, normalizedTopic]);
}

/**
 * In-memory atomic generation guard ensuring scope/topic changes drop late async results.
 * Zero persistence, zero `localStorage`.
 */
export function createLineageSessionGuard<TState = unknown>(
  onReset?: (generation: number, scopeKey: string) => void,
): LineageSessionGuard<TState> {
  let generation = 0;
  let scopeKey = '';
  let data: TState | null = null;

  const invalidate = () => {
    generation += 1;
    data = null;
    onReset?.(generation, scopeKey);
    return generation;
  };

  return {
    getGeneration: () => generation,
    getScopeKey: () => scopeKey,
    getData: () => data,
    updateScope: (nextScopeKey: string) => {
      if (nextScopeKey === scopeKey) {
        return generation;
      }
      scopeKey = nextScopeKey;
      return invalidate();
    },
    commit: (commitGen: number, commitScopeKey: string, nextData: TState) => {
      if (commitGen !== generation || commitScopeKey !== scopeKey) {
        return false;
      }
      data = nextData;
      return true;
    },
    invalidate,
  };
}

function normalizeScopeQualifier(raw: string): string {
  return raw
    .normalize('NFKC')
    .trim()
    .replace(/^[（(（\s]+|[）)）\s]+$/g, '')
    .replace(/^(?:仅限|只限|仅适用|只适用|仅对|只对|仅面向|只面向|限于|适用于|针对|面向)\s*/, '')
    .replace(/\s+/g, '');
}

/**
 * Decomposes a subject string + optional clause restriction into isolated
 * `(subjectKey, scopeQualifier)` (`COACH_RULES.md §1.1` item 5).
 */
export function extractSubjectAndScope(
  rawSubject: string,
  clauseScope?: string,
): { subjectKey: string; scopeQualifier: string } {
  const scopes: string[] = [];
  let core = rawSubject.normalize('NFKC').trim();

  // Extract trailing parenthetical scopes emitted by decisionPhrases.ts (`subject（scope）`)
  const parenMatch = /^(.+?)[（(]([^()（）]+)[）)]$/.exec(core);
  if (parenMatch) {
    core = parenMatch[1]!.trim();
    const extracted = normalizeScopeQualifier(parenMatch[2]!);
    if (extracted) scopes.push(extracted);
  }

  if (clauseScope) {
    const cleaned = normalizeScopeQualifier(clauseScope);
    if (cleaned && !scopes.includes(cleaned)) {
      scopes.push(cleaned);
    }
  }

  core = core
    .replace(/^(?:关于|对于|针对|将|把)\s*/, '')
    .replace(/(?:的)?(?:方案|提议|提案|决定|决议|结论|规则|安排)$/, '')
    .replace(/(?:问题|事项)$/, '')
    .trim();

  // Check explicit object/module prefix first (e.g., "模块A 付款时限", "支付订单超时时限").
  const objMatch = OBJECT_PREFIX_RE.exec(core);
  if (objMatch) {
    const objPrefix = objMatch[1]!.trim();
    const rest = core.slice(objMatch[0].length).trim();
    if (rest && rest.length >= 2) {
      // Split qualifiers like "本次秒杀订单付款时限" -> scope "本次秒杀", subject "订单付款时限"
      const isOrderWord = /^(?:全量|全部|普通|常规|秒杀|预售|团购|商品|售后|退款|支付)订单$/.test(
        objPrefix,
      );
      if (isOrderWord) {
        const qual = objPrefix.replace(/订单$/, '');
        if (qual && !scopes.includes(qual)) scopes.unshift(qual);
        core = `订单${rest}`;
      } else if (objPrefix !== '订单') {
        if (!scopes.includes(objPrefix)) scopes.unshift(objPrefix);
        core = rest;
      }
    }
  }

  // Check leading scope qualifier keywords (longest first).
  const lowerCore = core.toLowerCase();
  for (const qual of LEADING_SCOPE_QUALIFIERS) {
    if (lowerCore.startsWith(qual) && core.length > qual.length) {
      const remainder = core.slice(qual.length).replace(/^(?:的|之|内|中|版|\s)+/, '').trim();
      if (remainder.length >= 2) {
        if (!scopes.some((s) => s.toLowerCase() === qual)) {
          scopes.unshift(core.slice(0, qual.length));
        }
        core = remainder;
        break;
      }
    }
  }

  const subjectKey = key(core || rawSubject) || key(rawSubject);
  const scopeQualifier = scopes.filter(Boolean).join('，');
  return { subjectKey, scopeQualifier };
}

function normalizeValueText(raw: string | undefined): string {
  if (!raw) return '';
  return raw
    .normalize('NFKC')
    .trim()
    .replace(/[。!！；;，,]+$/, '')
    .replace(/\s+/g, ' ');
}

function extractValueFromText(text: string): string {
  const m = VALUE_EXTRACT_RE.exec(text.normalize('NFKC'));
  return m ? normalizeValueText(m[1]) : '';
}

function stripSentenceEnding(text: string): string {
  return text.normalize('NFKC').trim().replace(/[。！？!?；;\s]+$/, '');
}

function sourceToCitation(src: LineageUtteranceSource): LineageCitation {
  return {
    meeting_id: src.meetingId,
    meeting_title: src.meetingTitle,
    row: src.row,
    utterance_id: src.utteranceId,
    speaker_name: src.speakerName,
    start_ms: src.startMs,
    end_ms: src.endMs,
    started_at: src.startedAt,
    abs_time_ms: src.absTimeMs,
    text: src.text,
  };
}

function sourceToStep(kind: LineageStepKind, src: LineageUtteranceSource): LineageStepEvent {
  return {
    kind,
    meeting_id: src.meetingId,
    meeting_title: src.meetingTitle,
    row: src.row,
    utterance_id: src.utteranceId,
    speaker_name: src.speakerName,
    abs_time_ms: src.absTimeMs,
    start_ms: src.startMs,
    text: src.text,
  };
}

function dedupeCitations(list: readonly LineageCitation[]): LineageCitation[] {
  const seen = new Set<string>();
  const out: LineageCitation[] = [];
  for (const c of list) {
    const k = `${c.meeting_id}\0${c.row}\0${c.utterance_id}`;
    if (seen.has(k)) continue;
    seen.add(k);
    out.push(c);
  }
  out.sort((a, b) => {
    if (a.abs_time_ms !== b.abs_time_ms) return a.abs_time_ms - b.abs_time_ms;
    if (a.meeting_id !== b.meeting_id) return a.meeting_id < b.meeting_id ? -1 : 1;
    if (a.row !== b.row) return a.row - b.row;
    return a.utterance_id < b.utterance_id ? -1 : a.utterance_id > b.utterance_id ? 1 : 0;
  });
  return out;
}

function toCandidateRefs(citations: readonly LineageCitation[]): LineageCandidateRef[] {
  const out: LineageCandidateRef[] = [];
  const seen = new Set<string>();
  for (const c of citations) {
    if (c.row < 0 || c.row > LINEAGE_MAX_ROW) continue;
    const k = `${c.meeting_id}\0${c.row}\0${c.utterance_id}`;
    if (seen.has(k)) continue;
    seen.add(k);
    out.push({
      meeting_id: c.meeting_id,
      row: c.row,
      utterance_id: c.utterance_id,
    });
    if (out.length >= LINEAGE_MAX_REFS) break;
  }
  return out;
}

function appendCaution(existing: string | null, next: string): string {
  if (!existing) return next;
  if (existing.includes(next)) return existing;
  return `${existing} ${next}`;
}

interface ParsedTurnClause {
  kind: 'proposed' | 'decided' | 'changed' | 'withdrawn' | 'anaphoric_withdraw' | 'reply_only';
  subjectKey: string;
  scopeQualifier: string;
  valueText: string;
  fromValue: string;
  hasUnverifiedPremise: boolean;
  blockedOrRejected: boolean;
  withdrawCue: 'proposal' | 'decision' | 'any';
  rawText: string;
  offset: number;
  endOffset: number;
  src: LineageUtteranceSource;
}

function detectWithdrawCue(text: string): 'proposal' | 'decision' | 'any' {
  if (/提议|提案/.test(text)) return 'proposal';
  if (/决定|决议|结论/.test(text)) return 'decision';
  return 'any';
}

function parseSubjectAndValue(clauseBody: string): {
  subjectKey: string;
  scopeQualifier: string;
  valueText: string;
  fromValue: string;
} {
  let cleanBody = stripSentenceEnding(clauseBody);
  let clauseScope = '';
  const trailingScopeMatch = /[,，]\s*((?:仅限|只限|仅适用|只适用|仅对|只对|仅面向|只面向|限于|适用于|针对|面向).+)$/.exec(
    cleanBody,
  );
  if (trailingScopeMatch) {
    clauseScope = trailingScopeMatch[1]!;
    cleanBody = cleanBody.slice(0, trailingScopeMatch.index).trim();
  }

  const fromToMatch = /^(.+?)(?:从|由)([^改调整变修]+?)(?:更改为|调整为|变更为|修改为|改为|改成|改用|改到|调整到|修订为|变为|更新为)\s*(.+)$/.exec(
    cleanBody,
  );
  if (fromToMatch) {
    const { subjectKey, scopeQualifier } = extractSubjectAndScope(fromToMatch[1]!, clauseScope);
    return {
      subjectKey,
      scopeQualifier,
      fromValue: normalizeValueText(fromToMatch[2]),
      valueText: normalizeValueText(fromToMatch[3]),
    };
  }

  const explicitAssign = EXPLICIT_ASSIGN_SPLIT_RE.exec(cleanBody);
  if (explicitAssign) {
    const { subjectKey, scopeQualifier } = extractSubjectAndScope(explicitAssign[1]!, clauseScope);
    return {
      subjectKey,
      scopeQualifier,
      fromValue: '',
      valueText: normalizeValueText(explicitAssign[2]),
    };
  }

  const copulaMatch = FALLBACK_COPULA_SPLIT_RE.exec(cleanBody);
  if (copulaMatch && !BAD_COPULA_HEAD_RE.test(copulaMatch[1]!.trim())) {
    const { subjectKey, scopeQualifier } = extractSubjectAndScope(copulaMatch[1]!, clauseScope);
    return {
      subjectKey,
      scopeQualifier,
      fromValue: '',
      valueText: normalizeValueText(copulaMatch[2]),
    };
  }

  const implicitMatch = IMPLICIT_METRIC_RE.exec(cleanBody);
  if (implicitMatch) {
    const { subjectKey, scopeQualifier } = extractSubjectAndScope(implicitMatch[1]!, clauseScope);
    return {
      subjectKey,
      scopeQualifier,
      fromValue: '',
      valueText: normalizeValueText(implicitMatch[2]),
    };
  }

  const { subjectKey, scopeQualifier } = extractSubjectAndScope(cleanBody, clauseScope);
  return {
    subjectKey,
    scopeQualifier,
    fromValue: '',
    valueText: extractValueFromText(cleanBody),
  };
}

function isGenericSubjectText(raw: string): boolean {
  const cleaned = raw.normalize('NFKC').trim().replace(/[。!！；;，,\s]+$/g, '');
  if (!cleaned) return true;
  return /^(?:这|那|原|原来|之前|上次|刚才|刚刚|上一个|前面|以上|上述|之前的|其|它|该|此)?(?:个|项|条|份|次|版|上一版|一版)?的?(?:决定|决议|问题|提案|提议|方案|结论|事项|内容|意见|事|需求|说法|安排|事情|点|项|了)?$/.test(
    cleaned,
  );
}

/**
 * Supplements `traceDecisions` for cross-meeting proposals, anaphoric withdrawals,
 * standalone changes without prior baseline, and reply-only turns.
 */
function parseSupplementalClauses(src: LineageUtteranceSource): ParsedTurnClause[] {
  const raw = src.text.normalize('NFKC').trim();
  if (!raw) return [];
  const clauses: ParsedTurnClause[] = [];

  for (const partMatch of raw.matchAll(/[^。！？!?；;\r\n]+[？?]?/g)) {
    const sentence = partMatch[0]!.trim();
    if (!sentence) continue;
    const offset = partMatch.index ?? 0;
    const endOffset = offset + partMatch[0]!.length;
    const bare = stripSentenceEnding(sentence);
    if (!bare) continue;

    // Interrogative guard: never promote a question to decided/withdrawn/changed/proposed.
    if (/[？?]$/.test(sentence) || QUESTION_CUE_RE.test(bare)) {
      continue;
    }

    // Negated decision/withdrawal phrasing is not an affirmative transition.
    if (NEGATED_ACTION_RE.test(bare)) {
      continue;
    }

    const st = sentenceStatus(sentence);
    const blockedOrRejected = st.blocked || BLOCKED_OR_REJECTED_RE.test(sentence);
    const hasUnverifiedPremise = blockedOrRejected || UNVERIFIED_PREMISE_RE.test(sentence);

    if (ANAPHORIC_WITHDRAW_RE.test(bare)) {
      clauses.push({
        kind: 'anaphoric_withdraw',
        subjectKey: '',
        scopeQualifier: '',
        valueText: '',
        fromValue: '',
        hasUnverifiedPremise,
        blockedOrRejected,
        withdrawCue: detectWithdrawCue(bare),
        rawText: sentence,
        offset,
        endOffset,
        src,
      });
      continue;
    }

    const proposalMatch = PROPOSAL_RE.exec(bare);
    if (proposalMatch) {
      const parsed = parseSubjectAndValue(proposalMatch[1]!);
      if (parsed.subjectKey && !isGenericSubjectText(parsed.subjectKey)) {
        clauses.push({
          kind: 'proposed',
          ...parsed,
          hasUnverifiedPremise,
          blockedOrRejected,
          withdrawCue: 'any',
          rawText: sentence,
          offset,
          endOffset,
          src,
        });
      }
      continue;
    }

    const withdrawTarget = !/更改为|调整为|改为|改成/.test(bare)
      ? matchExplicitWithdrawalTarget(bare)
      : null;
    if (withdrawTarget !== null) {
      if (isGenericSubjectText(withdrawTarget)) {
        clauses.push({
          kind: 'anaphoric_withdraw',
          subjectKey: '',
          scopeQualifier: '',
          valueText: '',
          fromValue: '',
          hasUnverifiedPremise,
          blockedOrRejected,
          withdrawCue: detectWithdrawCue(bare),
          rawText: sentence,
          offset,
          endOffset,
          src,
        });
      } else {
        const parsed = parseSubjectAndValue(withdrawTarget);
        clauses.push({
          kind: 'withdrawn',
          ...parsed,
          hasUnverifiedPremise,
          blockedOrRejected,
          withdrawCue: detectWithdrawCue(bare),
          rawText: sentence,
          offset,
          endOffset,
          src,
        });
      }
      continue;
    }

    // Leave undecided/pending sentences for read-only `traceDecisions`.
    if (UNDECIDED_ENDING_RE.test(bare)) {
      continue;
    }

    const decisionMatch = EXPLICIT_DECISION_RE.exec(bare);
    if (decisionMatch) {
      const parsed = parseSubjectAndValue(decisionMatch[1]!);
      if (parsed.subjectKey && !isGenericSubjectText(parsed.subjectKey)) {
        clauses.push({
          kind: 'decided',
          ...parsed,
          hasUnverifiedPremise,
          blockedOrRejected,
          withdrawCue: 'any',
          rawText: sentence,
          offset,
          endOffset,
          src,
        });
      }
      continue;
    }

    const changeMatch = STANDALONE_CHANGE_RE.exec(bare);
    if (changeMatch) {
      const head = changeMatch[1]!.trim();
      const val = normalizeValueText(changeMatch[2]);
      if (val) {
        const parsed = head
          ? parseSubjectAndValue(`${head}改为${val}`)
          : { subjectKey: '', scopeQualifier: '', valueText: val, fromValue: '' };
        clauses.push({
          kind: 'changed',
          ...parsed,
          hasUnverifiedPremise,
          blockedOrRejected,
          withdrawCue: 'any',
          rawText: sentence,
          offset,
          endOffset,
          src,
        });
      }
      continue;
    }

    if (STANDALONE_REPLY_ONLY_RE.test(bare)) {
      clauses.push({
        kind: 'reply_only',
        subjectKey: '',
        scopeQualifier: '',
        valueText: '',
        fromValue: '',
        hasUnverifiedPremise: false,
        blockedOrRejected: false,
        withdrawCue: 'any',
        rawText: sentence,
        offset,
        endOffset,
        src,
      });
    }
  }

  return clauses;
}

interface InternalEntry {
  id: string;
  subjectKey: string;
  scopeQualifier: string;
  valueText: string;
  originKind: 'proposed' | 'decided' | 'changed' | 'withdrawn' | 'pending' | 'reply_only';
  status: LineageStatus;
  state: LineageUiState;
  caution: string | null;
  questionOnly: boolean;
  hasUnverifiedPremise: boolean;
  sameNameDistinctObject: boolean;
  hasDistinctScopeSiblings: boolean;
  multiDetachedAmbiguous: boolean;
  endedBySrc: LineageUtteranceSource | null;
  originSrc: LineageUtteranceSource;
  citationSources: LineageUtteranceSource[];
  steps: LineageStepEvent[];
  openForWithdrawal: boolean;
}

function makeEntryKey(subjectKey: string, scopeQualifier: string): string {
  return `${subjectKey}\0${scopeQualifier}`;
}

function scopeMatchesForWithdrawal(candidate: InternalEntry, withdrawScope: string): boolean {
  if (!withdrawScope) return true;
  return candidate.scopeQualifier === withdrawScope;
}

function matchesPredecessorValue(entry: InternalEntry, expected: string): boolean {
  if (!expected) return true;
  const canonical = (value: string) => normalizeValueText(value).replace(/(\d)\s+(?=[^\d\s])/g, '$1');
  return canonical(entry.valueText) === canonical(expected);
}

function formatSummary(entry: InternalEntry): string {
  const scopePart = entry.scopeQualifier ? `【${entry.scopeQualifier}】` : '';
  const subjectPart = entry.subjectKey || '未指明议题';
  const valuePart = entry.valueText ? `：${entry.valueText}` : '';
  const statusLabel =
    entry.status === 'active'
      ? '当前有效'
      : entry.status === 'withdrawn'
        ? '已撤回'
        : entry.status === 'superseded'
          ? '已替代'
          : entry.status === 'conflict'
            ? '同刻冲突（待核）'
            : '待复核';
  return `${scopePart}${subjectPart}${valuePart}（${statusLabel}）`;
}

function finalizeEntry(entry: InternalEntry, slot: number): LineageTimelineEntry {
  const citations = dedupeCitations(entry.citationSources.map(sourceToCitation));
  return {
    id: entry.id,
    slot,
    subjectKey: entry.subjectKey || '未指明议题',
    scopeQualifier: entry.scopeQualifier,
    valueText: entry.valueText,
    summary: formatSummary(entry),
    status: entry.status,
    state: entry.state,
    caution: entry.caution,
    questionOnly: entry.questionOnly,
    hasUnverifiedPremise: entry.hasUnverifiedPremise,
    sameNameDistinctObject: entry.sameNameDistinctObject,
    hasDistinctScopeSiblings: entry.hasDistinctScopeSiblings,
    multiDetachedAmbiguous: entry.multiDetachedAmbiguous,
    endedBy: entry.endedBySrc ? sourceToCitation(entry.endedBySrc) : null,
    citations,
    events: entry.steps,
  };
}

function mapDecisionEventToStatus(ev: DecisionEvent): {
  status: LineageStatus;
  state: LineageUiState;
} {
  if (ev.caution?.includes('同刻发言')) {
    return { status: 'conflict', state: 'uncertain' };
  }
  if (ev.state === 'withdrawn' || ev.kind === 'withdrawn') {
    return { status: 'withdrawn', state: 'withdrawn' };
  }
  if (ev.state === 'superseded') {
    return { status: 'superseded', state: 'superseded' };
  }
  if (ev.state === 'closed') {
    return { status: 'active', state: 'closed' };
  }
  if (ev.state === 'current' && !ev.caution) {
    return { status: 'active', state: 'current' };
  }
  return { status: 'ambiguous', state: 'uncertain' };
}

function matchesTopic(entry: LineageTimelineEntry, topicNormalized: string): boolean {
  if (!topicNormalized) return true;
  if (
    mentions(entry.subjectKey, topicNormalized) ||
    mentions(entry.scopeQualifier, topicNormalized) ||
    mentions(entry.valueText, topicNormalized) ||
    mentions(entry.summary, topicNormalized)
  ) {
    return true;
  }
  for (const step of entry.events) {
    if (mentions(step.text, topicNormalized)) return true;
  }
  for (const c of entry.citations) {
    if (mentions(c.text, topicNormalized)) return true;
  }
  return false;
}

/**
 * Core Wave 30 Batch III cross-meeting lineage builder.
 * Always executes Stage A on the full unfiltered selection BEFORE Stage B topic projection.
 */
export function buildCrossMeetingLineage(options: BuildLineageOptions): LineageBuildResult {
  const { selectedMeetings, catalogMeetings } = options;
  let topicNormalized = '';
  try {
    topicNormalized = normalizeLineageTopic(options.topic ?? '').normalized;
  } catch {
    topicNormalized = (options.topic ?? '').trim();
  }

  // Canonicalize meeting order strictly by (started_at_ms, meeting_id) for permutation invariance.
  const canonicalMeetings = [...selectedMeetings]
    .map((loaded) => ({
      loaded,
      startedAtMs: parseStrictIsoMs(loaded.meeting.started_at),
      meetingId: loaded.meeting.id,
    }))
    .sort((a, b) => {
      const timeCmp = compareFiniteMs(a.startedAtMs, b.startedAtMs);
      if (timeCmp !== 0) return timeCmp;
      return a.meetingId < b.meetingId ? -1 : a.meetingId > b.meetingId ? 1 : 0;
    });

  const selectedMeetingIds = canonicalMeetings.map((m) => m.meetingId);
  const selectedIdSet = new Set(selectedMeetingIds);
  const inferredCurrentId =
    options.currentMeetingId ?? canonicalMeetings.at(-1)?.meetingId ?? '';
  const inferredPriorIds = selectedMeetingIds.filter((id) => id !== inferredCurrentId);
  const scopeKey = deriveLineageScopeKey(inferredCurrentId, inferredPriorIds, topicNormalized);

  // Build zero-padded Speech adapter + local unwrap Map<speechId, LineageUtteranceSource>.
  const speeches: Speech[] = [];
  const sourceBySpeechId = new Map<string, LineageUtteranceSource>();

  for (const { loaded, startedAtMs, meetingId } of canonicalMeetings) {
    const meetingTitle = (loaded.meeting.title ?? '').trim() || '未命名会议';
    const startedAt = loaded.meeting.started_at ?? '';
    for (let row = 0; row < loaded.utterances.length; row += 1) {
      const u = loaded.utterances[row]!;
      const isFinal = (u as { is_final?: boolean }).is_final !== false;
      const text = typeof u.text === 'string' ? u.text : '';
      if (!isFinal || text.trim().length === 0) continue;

      const speechId = encodeLineageSpeechId(meetingId, row, u.utterance_id);
      const absTimeMs = startedAtMs + u.start_ms;
      const src: LineageUtteranceSource = {
        speechId,
        meetingId,
        meetingTitle,
        startedAt,
        startedAtMs,
        row,
        utteranceId: u.utterance_id,
        speakerId: u.speaker_id ?? '',
        speakerName: u.speaker_name || u.speaker_id || '未知发言人',
        startMs: u.start_ms,
        endMs: u.end_ms,
        absTimeMs,
        text,
      };
      sourceBySpeechId.set(speechId, src);
      speeches.push({
        id: speechId,
        meetingId,
        meetingTitle,
        startedAt,
        speaker: src.speakerName,
        startMs: u.start_ms,
        text,
      });
    }
  }

  // Canonical deterministic speech order matching decisions.ts:329.
  const orderedSources = [...sourceBySpeechId.values()].sort((a, b) => {
    const timeCmp = compareFiniteMs(a.absTimeMs, b.absTimeMs);
    if (timeCmp !== 0) return timeCmp;
    return a.speechId < b.speechId ? -1 : a.speechId > b.speechId ? 1 : 0;
  });

  // Pre-scan (time, meetingId) groups for >=2 detached qualifiers (COACH_RULES.md §1.1 item 2, B-2).
  const detachedByGroup = new Map<string, LineageUtteranceSource[]>();
  const previousGroup = new Map<string, string>();
  const nextGroup = new Map<string, string>();
  for (const src of orderedSources) {
    const group = `${src.absTimeMs}/${src.meetingId}`;
    if (isDetachedQualifierText(src.text)) {
      const list = detachedByGroup.get(group) ?? [];
      list.push(src);
      detachedByGroup.set(group, list);
    }
    const prev = previousGroup.get(src.meetingId);
    if (prev && prev !== group) {
      nextGroup.set(prev, group);
    }
    previousGroup.set(src.meetingId, group);
  }

  const multiDetachedGroups = new Set<string>();
  for (const [group, list] of detachedByGroup) {
    if (list.length >= 2) {
      multiDetachedGroups.add(group);
    }
  }

  const getMultiDetachedSources = (src: LineageUtteranceSource): LineageUtteranceSource[] => {
    const group = `${src.absTimeMs}/${src.meetingId}`;
    if (multiDetachedGroups.has(group)) {
      return detachedByGroup.get(group) ?? [];
    }
    const next = nextGroup.get(group);
    if (next && multiDetachedGroups.has(next)) {
      return detachedByGroup.get(next) ?? [];
    }
    return [];
  };

  // ==================== STAGE A: FULL UNFILTERED SELECTION ====================
  // 1) Read-only `traceDecisions` on unfiltered speeches (`topic = ''`).
  const baseReport = traceDecisions(speeches, '');
  const baseEventBySpeechId = new Map<string, DecisionEvent[]>();
  for (const ev of baseReport.timeline) {
    const list = baseEventBySpeechId.get(ev.atId) ?? [];
    list.push(ev);
    baseEventBySpeechId.set(ev.atId, list);
  }

  // 2) Cross-meeting lifecycle & (subject_key, scope_qualifier) state machine.
  const entries: InternalEntry[] = [];
  const activeByKey = new Map<string, InternalEntry[]>();
  const processedSpeechKeys = new Set<string>();

  const registerEntry = (entry: InternalEntry) => {
    entries.push(entry);
    if (entry.openForWithdrawal && entry.subjectKey) {
      const k = makeEntryKey(entry.subjectKey, entry.scopeQualifier);
      const list = activeByKey.get(k) ?? [];
      list.push(entry);
      activeByKey.set(k, list);
    }
  };

  const getOpenEntries = (): InternalEntry[] =>
    entries.filter((e) => e.openForWithdrawal && e.status !== 'withdrawn' && e.status !== 'superseded');

  const markMultiDetachedIfNeeded = (entry: InternalEntry, src: LineageUtteranceSource) => {
    const detachedPeers = getMultiDetachedSources(src);
    if (detachedPeers.length >= 2) {
      entry.multiDetachedAmbiguous = true;
      entry.status = 'ambiguous';
      entry.state = 'uncertain';
      entry.caution = appendCaution(
        entry.caution,
        '同刻存在多条补充限定或撤回句，已保留待人工核对全部原话。',
      );
      entry.citationSources.push(...detachedPeers);
    }
  };

  for (const src of orderedSources) {
    const supClauses = parseSupplementalClauses(src);
    const baseEvents = baseEventBySpeechId.get(src.speechId) ?? [];
    const handledRanges: Array<[number, number]> = [];

    // Process supplemental clauses (cross-meeting proposals, anaphoric withdrawals,
    // standalone changes, explicit decisions with scope prefixes, and reply-only turns).
    // Note: DO NOT skip untouched sentences in the same utterance — `baseEvents` below
    // still processes any sentence not covered by `handledRanges`.
    for (const clause of supClauses) {
      handledRanges.push([clause.offset, clause.endOffset]);

      // Blocked / rejected / deferred clauses NEVER mutate prior decisions or become active.
      if (clause.blockedOrRejected) {
        const blockedEntry: InternalEntry = {
          id: `entry-${src.meetingId}-${src.row}-${entries.length + 1}`,
          subjectKey: clause.subjectKey || '受阻或待审事项',
          scopeQualifier: clause.scopeQualifier,
          valueText: clause.valueText,
          originKind:
            clause.kind === 'anaphoric_withdraw' ? 'withdrawn' : clause.kind,
          status: 'ambiguous',
          state: 'uncertain',
          caution: '原话含未获批、驳回、暂缓或异议表述，未作为有效结论，请人工核对。',
          questionOnly: false,
          hasUnverifiedPremise: true,
          sameNameDistinctObject: false,
          hasDistinctScopeSiblings: false,
          multiDetachedAmbiguous: false,
          endedBySrc: null,
          originSrc: src,
          citationSources: [src],
          steps: [sourceToStep(clause.kind === 'anaphoric_withdraw' ? 'withdrawn' : clause.kind, src)],
          openForWithdrawal: false,
        };
        markMultiDetachedIfNeeded(blockedEntry, src);
        registerEntry(blockedEntry);
        processedSpeechKeys.add(`${src.speechId}\0${clause.subjectKey}\0${clause.scopeQualifier}`);
        continue;
      }

      if (clause.kind === 'anaphoric_withdraw') {
        const sameInstantPeers = getOpenEntries().filter(
          (e) =>
            Number.isFinite(src.absTimeMs) &&
            e.originSrc.absTimeMs === src.absTimeMs &&
            e.originSrc.speechId !== src.speechId,
        );
        if (sameInstantPeers.length > 0) {
          const allPeersSrc = [...sameInstantPeers.map((p) => p.originSrc), src];
          for (const peer of sameInstantPeers) {
            peer.status = 'conflict';
            peer.state = 'uncertain';
            peer.caution = appendCaution(peer.caution, '同刻发言无法判定先后，请人工核对。');
            peer.citationSources.push(...allPeersSrc);
          }
          const conflictEntry: InternalEntry = {
            id: `entry-${src.meetingId}-${src.row}-${entries.length + 1}`,
            subjectKey: '撤回事项（同刻冲突）',
            scopeQualifier: '',
            valueText: '',
            originKind: 'withdrawn',
            status: 'conflict',
            state: 'uncertain',
            caution: '同刻发言无法判定先后，请人工核对。',
            questionOnly: false,
            hasUnverifiedPremise: clause.hasUnverifiedPremise,
            sameNameDistinctObject: false,
            hasDistinctScopeSiblings: false,
            multiDetachedAmbiguous: false,
            endedBySrc: null,
            originSrc: src,
            citationSources: allPeersSrc,
            steps: [sourceToStep('conflict', src)],
            openForWithdrawal: false,
          };
          markMultiDetachedIfNeeded(conflictEntry, src);
          registerEntry(conflictEntry);
          processedSpeechKeys.add(`${src.speechId}\0anaphoric`);
          continue;
        }

        const priorOpen = getOpenEntries().filter(
          (e) =>
            Number.isFinite(e.originSrc.absTimeMs) &&
            Number.isFinite(src.absTimeMs) &&
            e.originSrc.absTimeMs < src.absTimeMs,
        );
        const typedCandidates =
          clause.withdrawCue === 'proposal'
            ? priorOpen.filter((e) => e.originKind === 'proposed')
            : clause.withdrawCue === 'decision'
              ? priorOpen.filter((e) => e.originKind === 'decided' || e.originKind === 'changed')
              : priorOpen;
        const pool = typedCandidates.length > 0 ? typedCandidates : priorOpen;
        const uniqueKeys = new Set(pool.map((e) => makeEntryKey(e.subjectKey, e.scopeQualifier)));

        if (uniqueKeys.size === 1) {
          for (const target of pool) {
            target.status = 'withdrawn';
            target.state = 'withdrawn';
            target.openForWithdrawal = false;
            target.endedBySrc = src;
            target.citationSources.push(src);
            target.steps.push(sourceToStep('withdrawn', src));
            markMultiDetachedIfNeeded(target, src);
          }
        } else if (uniqueKeys.size > 1) {
          for (const target of pool) {
            target.status = 'ambiguous';
            target.state = 'uncertain';
            target.caution = appendCaution(
              target.caution,
              '存在多项在先议题，撤回指代不唯一，请人工核对。',
            );
            target.citationSources.push(src);
            target.steps.push(sourceToStep('withdrawn', src));
          }
        } else {
          const orphanWithdraw: InternalEntry = {
            id: `entry-${src.meetingId}-${src.row}-${entries.length + 1}`,
            subjectKey: '撤回事项（前驱缺失）',
            scopeQualifier: '',
            valueText: '',
            originKind: 'withdrawn',
            status: 'ambiguous',
            state: 'uncertain',
            caution: '缺少对应的在先提议或决定（前驱可能未选入或已删除），请人工核对。',
            questionOnly: false,
            hasUnverifiedPremise: clause.hasUnverifiedPremise,
            sameNameDistinctObject: false,
            hasDistinctScopeSiblings: false,
            multiDetachedAmbiguous: false,
            endedBySrc: null,
            originSrc: src,
            citationSources: [src],
            steps: [sourceToStep('withdrawn', src)],
            openForWithdrawal: false,
          };
          markMultiDetachedIfNeeded(orphanWithdraw, src);
          registerEntry(orphanWithdraw);
        }
        processedSpeechKeys.add(`${src.speechId}\0anaphoric`);
        continue;
      }

      if (clause.kind === 'reply_only') {
        const replyEntry: InternalEntry = {
          id: `entry-${src.meetingId}-${src.row}-${entries.length + 1}`,
          subjectKey: '疑似回应（待确认指向）',
          scopeQualifier: '',
          valueText: stripSentenceEnding(clause.rawText),
          originKind: 'reply_only',
          status: 'ambiguous',
          state: 'uncertain',
          caution: '仅有疑似回应，缺少可核对的在先议题或前驱，请人工核对。',
          questionOnly: false,
          hasUnverifiedPremise: false,
          sameNameDistinctObject: false,
          hasDistinctScopeSiblings: false,
          multiDetachedAmbiguous: false,
          endedBySrc: null,
          originSrc: src,
          citationSources: [src],
          steps: [sourceToStep('reply_only', src)],
          openForWithdrawal: false,
        };
        markMultiDetachedIfNeeded(replyEntry, src);
        registerEntry(replyEntry);
        processedSpeechKeys.add(`${src.speechId}\0reply`);
        continue;
      }

      if (clause.kind === 'withdrawn') {
        const sameInstantMatches = getOpenEntries().filter(
          (e) =>
            Number.isFinite(src.absTimeMs) &&
            e.originSrc.absTimeMs === src.absTimeMs &&
            e.originSrc.speechId !== src.speechId &&
            (!clause.subjectKey || e.subjectKey === clause.subjectKey) &&
            scopeMatchesForWithdrawal(e, clause.scopeQualifier) &&
            matchesPredecessorValue(e, clause.valueText),
        );
        if (sameInstantMatches.length > 0) {
          const allPeersSrc = [...sameInstantMatches.map((p) => p.originSrc), src];
          for (const peer of sameInstantMatches) {
            peer.status = 'conflict';
            peer.state = 'uncertain';
            peer.caution = appendCaution(peer.caution, '同刻发言无法判定先后，请人工核对。');
            peer.citationSources.push(...allPeersSrc);
          }
          const conflictEntry: InternalEntry = {
            id: `entry-${src.meetingId}-${src.row}-${entries.length + 1}`,
            subjectKey: clause.subjectKey || '撤回事项（同刻冲突）',
            scopeQualifier: clause.scopeQualifier,
            valueText: clause.valueText,
            originKind: 'withdrawn',
            status: 'conflict',
            state: 'uncertain',
            caution: '同刻发言无法判定先后，请人工核对。',
            questionOnly: false,
            hasUnverifiedPremise: clause.hasUnverifiedPremise,
            sameNameDistinctObject: false,
            hasDistinctScopeSiblings: false,
            multiDetachedAmbiguous: false,
            endedBySrc: null,
            originSrc: src,
            citationSources: allPeersSrc,
            steps: [sourceToStep('conflict', src)],
            openForWithdrawal: false,
          };
          markMultiDetachedIfNeeded(conflictEntry, src);
          registerEntry(conflictEntry);
          processedSpeechKeys.add(`${src.speechId}\0${clause.subjectKey}\0${clause.scopeQualifier}`);
          continue;
        }

        const matches = getOpenEntries().filter(
          (e) =>
            Number.isFinite(e.originSrc.absTimeMs) &&
            Number.isFinite(src.absTimeMs) &&
            e.originSrc.absTimeMs < src.absTimeMs &&
            (!clause.subjectKey || e.subjectKey === clause.subjectKey) &&
            scopeMatchesForWithdrawal(e, clause.scopeQualifier) &&
            matchesPredecessorValue(e, clause.valueText),
        );
        if (matches.length === 1) {
          const target = matches[0]!;
          target.status = 'withdrawn';
          target.state = 'withdrawn';
          target.openForWithdrawal = false;
          target.endedBySrc = src;
          target.citationSources.push(src);
          target.steps.push(sourceToStep('withdrawn', src));
          markMultiDetachedIfNeeded(target, src);
        } else if (matches.length > 1) {
          for (const target of matches) {
            target.status = 'ambiguous';
            target.state = 'uncertain';
            target.caution = appendCaution(
              target.caution,
              '撤回命中多项在先记录，请人工核对适用对象。',
            );
            target.citationSources.push(src);
            target.steps.push(sourceToStep('withdrawn', src));
          }
        } else {
          const unmatched: InternalEntry = {
            id: `entry-${src.meetingId}-${src.row}-${entries.length + 1}`,
            subjectKey: clause.subjectKey || '撤回事项（前驱缺失）',
            scopeQualifier: clause.scopeQualifier,
            valueText: clause.valueText,
            originKind: 'withdrawn',
            status: 'ambiguous',
            state: 'uncertain',
            caution: '缺少对应的在先提议或决定（前驱可能未选入或已删除），请人工核对。',
            questionOnly: false,
            hasUnverifiedPremise: clause.hasUnverifiedPremise,
            sameNameDistinctObject: false,
            hasDistinctScopeSiblings: false,
            multiDetachedAmbiguous: false,
            endedBySrc: null,
            originSrc: src,
            citationSources: [src],
            steps: [sourceToStep('withdrawn', src)],
            openForWithdrawal: false,
          };
          markMultiDetachedIfNeeded(unmatched, src);
          registerEntry(unmatched);
        }
        processedSpeechKeys.add(`${src.speechId}\0${clause.subjectKey}\0${clause.scopeQualifier}`);
        continue;
      }

      if (clause.kind === 'changed' || (clause.kind === 'decided' && clause.fromValue)) {
        const sameKeyOpen = getOpenEntries().filter(
          (e) =>
            e.subjectKey === clause.subjectKey &&
            e.scopeQualifier === clause.scopeQualifier &&
            matchesPredecessorValue(e, clause.fromValue) &&
            Number.isFinite(e.originSrc.absTimeMs) &&
            Number.isFinite(src.absTimeMs) &&
            e.originSrc.absTimeMs < src.absTimeMs,
        );
        if (sameKeyOpen.length === 0) {
          const missingBase: InternalEntry = {
            id: `entry-${src.meetingId}-${src.row}-${entries.length + 1}`,
            subjectKey: clause.subjectKey || '变更事项（前驱缺失）',
            scopeQualifier: clause.scopeQualifier,
            valueText: clause.valueText,
            originKind: 'changed',
            status: 'ambiguous',
            state: 'uncertain',
            caution: '缺少被修改的在先决定（前驱可能未选入或已删除），请人工核对。',
            questionOnly: false,
            hasUnverifiedPremise: clause.hasUnverifiedPremise,
            sameNameDistinctObject: false,
            hasDistinctScopeSiblings: false,
            multiDetachedAmbiguous: false,
            endedBySrc: null,
            originSrc: src,
            citationSources: [src],
            steps: [sourceToStep('changed', src)],
            openForWithdrawal: false,
          };
          markMultiDetachedIfNeeded(missingBase, src);
          registerEntry(missingBase);
        } else {
          for (const prior of sameKeyOpen) {
            prior.status = 'superseded';
            prior.state = 'superseded';
            prior.openForWithdrawal = false;
            prior.endedBySrc = src;
            prior.citationSources.push(src);
            prior.steps.push(sourceToStep('changed', src));
          }
          const nextEntry: InternalEntry = {
            id: `entry-${src.meetingId}-${src.row}-${entries.length + 1}`,
            subjectKey: clause.subjectKey,
            scopeQualifier: clause.scopeQualifier,
            valueText: clause.valueText,
            originKind: 'changed',
            status: clause.hasUnverifiedPremise ? 'ambiguous' : 'active',
            state: clause.hasUnverifiedPremise ? 'uncertain' : 'current',
            caution: clause.hasUnverifiedPremise
              ? '包含未经核实的前提或条件，请人工核对。'
              : null,
            questionOnly: false,
            hasUnverifiedPremise: clause.hasUnverifiedPremise,
            sameNameDistinctObject: false,
            hasDistinctScopeSiblings: false,
            multiDetachedAmbiguous: false,
            endedBySrc: null,
            originSrc: src,
            citationSources: [...sameKeyOpen.flatMap((p) => p.citationSources), src],
            steps: [...sameKeyOpen.flatMap((p) => p.steps), sourceToStep('changed', src)],
            openForWithdrawal: true,
          };
          markMultiDetachedIfNeeded(nextEntry, src);
          registerEntry(nextEntry);
        }
        processedSpeechKeys.add(`${src.speechId}\0${clause.subjectKey}\0${clause.scopeQualifier}`);
        continue;
      }

      // `proposed` or `decided`
      const k = makeEntryKey(clause.subjectKey, clause.scopeQualifier);
      const existingSameKey = (activeByKey.get(k) ?? []).filter(
        (e) => e.openForWithdrawal && e.status !== 'withdrawn' && e.status !== 'superseded',
      );
      const isProposal = clause.kind === 'proposed';

      // Check same-instant conflict with another utterance asserting on the same key.
      const sameInstantPeers = existingSameKey.filter(
        (e) =>
          Number.isFinite(src.absTimeMs) &&
          e.originSrc.absTimeMs === src.absTimeMs &&
          e.originSrc.speechId !== src.speechId,
      );
      if (sameInstantPeers.length > 0) {
        const allPeersSrc = [...sameInstantPeers.map((p) => p.originSrc), src];
        for (const peer of sameInstantPeers) {
          peer.status = 'conflict';
          peer.state = 'uncertain';
          peer.caution = appendCaution(peer.caution, '同刻发言无法判定先后，请人工核对。');
          peer.citationSources.push(...allPeersSrc);
        }
        const conflictEntry: InternalEntry = {
          id: `entry-${src.meetingId}-${src.row}-${entries.length + 1}`,
          subjectKey: clause.subjectKey,
          scopeQualifier: clause.scopeQualifier,
          valueText: clause.valueText,
          originKind: clause.kind,
          status: 'conflict',
          state: 'uncertain',
          caution: '同刻发言无法判定先后，请人工核对。',
          questionOnly: false,
          hasUnverifiedPremise: clause.hasUnverifiedPremise,
          sameNameDistinctObject: false,
          hasDistinctScopeSiblings: false,
          multiDetachedAmbiguous: false,
          endedBySrc: null,
          originSrc: src,
          citationSources: allPeersSrc,
          steps: [sourceToStep('conflict', src)],
          openForWithdrawal: true,
        };
        markMultiDetachedIfNeeded(conflictEntry, src);
        registerEntry(conflictEntry);
        processedSpeechKeys.add(`${src.speechId}\0${k}`);
        continue;
      }

      // Check same-speech duplicate conclusion on the exact same key with conflicting values (#11).
      const sameSpeechPeers = !isProposal
        ? existingSameKey.filter(
            (e) => e.originSrc.speechId === src.speechId && e.valueText !== clause.valueText,
          )
        : [];
      if (sameSpeechPeers.length > 0) {
        for (const peer of sameSpeechPeers) {
          peer.status = 'ambiguous';
          peer.state = 'uncertain';
          peer.caution = appendCaution(peer.caution, '同一条发言内包含多处同题结论，请人工核对。');
        }
        const ambEntry: InternalEntry = {
          id: `entry-${src.meetingId}-${src.row}-${entries.length + 1}`,
          subjectKey: clause.subjectKey,
          scopeQualifier: clause.scopeQualifier,
          valueText: clause.valueText,
          originKind: clause.kind,
          status: 'ambiguous',
          state: 'uncertain',
          caution: '同一条发言内包含多处同题结论，请人工核对。',
          questionOnly: false,
          hasUnverifiedPremise: clause.hasUnverifiedPremise,
          sameNameDistinctObject: false,
          hasDistinctScopeSiblings: false,
          multiDetachedAmbiguous: false,
          endedBySrc: null,
          originSrc: src,
          citationSources: [src],
          steps: [sourceToStep(clause.kind, src)],
          openForWithdrawal: true,
        };
        markMultiDetachedIfNeeded(ambEntry, src);
        registerEntry(ambEntry);
        processedSpeechKeys.add(`${src.speechId}\0${k}`);
        continue;
      }

      // If a later decided statement supersedes an earlier open item with exact same (subject, scope):
      if (!isProposal && existingSameKey.length > 0) {
        for (const prior of existingSameKey) {
          prior.status = 'superseded';
          prior.state = 'superseded';
          prior.openForWithdrawal = false;
          prior.endedBySrc = src;
          prior.citationSources.push(src);
          prior.steps.push(sourceToStep('decided', src));
        }
      }

      const entry: InternalEntry = {
        id: `entry-${src.meetingId}-${src.row}-${entries.length + 1}`,
        subjectKey: clause.subjectKey,
        scopeQualifier: clause.scopeQualifier,
        valueText: clause.valueText,
        originKind: clause.kind,
        status: isProposal || clause.hasUnverifiedPremise ? 'ambiguous' : 'active',
        state: isProposal || clause.hasUnverifiedPremise ? 'uncertain' : 'current',
        caution: isProposal
          ? '属于提议/建议，尚未见正式确认或已等待后续核对。'
          : clause.hasUnverifiedPremise
            ? '包含未经核实的前提或条件，请人工核对。'
            : null,
        questionOnly: false,
        hasUnverifiedPremise: clause.hasUnverifiedPremise,
        sameNameDistinctObject: false,
        hasDistinctScopeSiblings: false,
        multiDetachedAmbiguous: false,
        endedBySrc: null,
        originSrc: src,
        citationSources: [src],
        steps: [sourceToStep(clause.kind, src)],
        openForWithdrawal: true,
      };
      markMultiDetachedIfNeeded(entry, src);
      registerEntry(entry);
      processedSpeechKeys.add(`${src.speechId}\0${k}`);
    }

    // Fallback: import any event discovered exclusively by read-only `traceDecisions`
    // for sentences NOT already covered by `handledRanges` (unwrapping zero-padded Speech.id).
    for (const ev of baseEvents) {
      if (ev.kind === 'pending' && ev.questionOnly) continue;
      // Guard against business-domain "取消订单"/"自动取消" surfaced by read-only `traceDecisions` (#6).
      if (
        ev.kind === 'withdrawn' &&
        /取消/.test(ev.detail) &&
        !/撤回|撤销|收回|废止|废除|作废/.test(ev.detail) &&
        !/(?:决定|决议|方案|提议|提案|结论|规则|规定|约定)/.test(ev.detail)
      ) {
        continue;
      }
      if (
        ev.offset !== undefined &&
        handledRanges.some(([s, e]) => ev.offset! >= s && ev.offset! < e)
      ) {
        continue;
      }
      const { subjectKey, scopeQualifier } = extractSubjectAndScope(ev.title, ev.scope);
      const dedupeKey = `${src.speechId}\0${subjectKey}\0${scopeQualifier}`;
      if (processedSpeechKeys.has(dedupeKey)) continue;

      const mapped = mapDecisionEventToStatus(ev);
      const unwrappedSources: LineageUtteranceSource[] = [];
      for (const sid of ev.sourceIds) {
        const mappedSrc = sourceBySpeechId.get(sid);
        if (mappedSrc) unwrappedSources.push(mappedSrc);
      }
      if (unwrappedSources.length === 0) unwrappedSources.push(src);

      const endedBySrc = ev.endedBy ? sourceBySpeechId.get(ev.endedBy) ?? null : null;
      const hasUnverifiedPremise = UNVERIFIED_PREMISE_RE.test(src.text);
      const entry: InternalEntry = {
        id: `entry-${src.meetingId}-${src.row}-${entries.length + 1}`,
        subjectKey,
        scopeQualifier,
        valueText: extractValueFromText(ev.detail),
        originKind:
          ev.kind === 'resolved'
            ? 'decided'
            : ev.kind === 'proposed' ||
                ev.kind === 'decided' ||
                ev.kind === 'changed' ||
                ev.kind === 'withdrawn' ||
                ev.kind === 'pending'
              ? ev.kind
              : 'decided',
        status: hasUnverifiedPremise && mapped.status === 'active' ? 'ambiguous' : mapped.status,
        state: hasUnverifiedPremise && mapped.state === 'current' ? 'uncertain' : mapped.state,
        caution: ev.caution ?? (hasUnverifiedPremise ? '包含未经核实的前提或条件，请人工核对。' : null),
        questionOnly: Boolean(ev.questionOnly),
        hasUnverifiedPremise,
        sameNameDistinctObject: false,
        hasDistinctScopeSiblings: false,
        multiDetachedAmbiguous: false,
        endedBySrc,
        originSrc: src,
        citationSources: unwrappedSources,
        steps: [
          sourceToStep(
            ev.kind === 'resolved'
              ? 'resolved'
              : ev.kind === 'proposed' ||
                  ev.kind === 'decided' ||
                  ev.kind === 'changed' ||
                  ev.kind === 'withdrawn' ||
                  ev.kind === 'pending'
                ? ev.kind
                : 'decided',
            src,
          ),
        ],
        openForWithdrawal: ev.state !== 'withdrawn' && ev.state !== 'superseded' && ev.state !== 'closed',
      };
      markMultiDetachedIfNeeded(entry, src);
      registerEntry(entry);
    }
  }

  // 3) Cross-entry same-instant conflict & same-name distinct-object check (COACH_RULES.md §1.1 item 5).
  const bySubject = new Map<string, InternalEntry[]>();
  for (const e of entries) {
    if (!e.subjectKey || e.subjectKey.includes('前驱缺失') || e.subjectKey.includes('疑似回应')) {
      continue;
    }
    const list = bySubject.get(e.subjectKey) ?? [];
    list.push(e);
    bySubject.set(e.subjectKey, list);
  }

  for (const group of bySubject.values()) {
    const activeGroup = group.filter(
      (e) => e.status !== 'withdrawn' && e.status !== 'superseded',
    );
    const nonEmptyScopes = new Set(
      activeGroup.map((e) => e.scopeQualifier).filter((s) => s.length > 0),
    );
    const hasEmptyScope = activeGroup.some((e) => e.scopeQualifier.length === 0);

    if (nonEmptyScopes.size >= 2) {
      // Distinct non-empty scope qualifiers remain isolated with their own values.
      for (const e of activeGroup) {
        e.hasDistinctScopeSiblings = true;
      }
    }

    if (hasEmptyScope && nonEmptyScopes.size >= 1) {
      // Unqualified item colliding with scoped item(s): cannot assume same object -> flag ambiguous.
      for (const e of activeGroup) {
        e.sameNameDistinctObject = true;
        e.status = 'ambiguous';
        e.state = 'uncertain';
        e.caution = appendCaution(
          e.caution,
          '存在同名但适用对象或条件不唯一的事项，已隔离防串值，请人工复核。',
        );
      }
    }
  }

  // Also check same-instant assertions (including withdrawals) across utterances on the same key.
  const byTimeAndSubject = new Map<string, InternalEntry[]>();
  for (const e of entries) {
    if (
      !Number.isFinite(e.originSrc.absTimeMs) ||
      !e.subjectKey ||
      e.originKind === 'reply_only' ||
      e.subjectKey.includes('前驱缺失') ||
      e.subjectKey.includes('疑似回应')
    ) {
      continue;
    }
    const tk = `${e.originSrc.absTimeMs}\0${e.subjectKey}\0${e.scopeQualifier}`;
    const list = byTimeAndSubject.get(tk) ?? [];
    list.push(e);
    byTimeAndSubject.set(tk, list);
  }
  const MISSING_BASE_CAUTION = '缺少被修改的在先决定（前驱可能未选入或已删除），请人工核对。';
  for (const group of byTimeAndSubject.values()) {
    const distinctSpeechIds = new Set(group.map((e) => e.originSrc.speechId));
    if (distinctSpeechIds.size > 1) {
      const peerSources = group.map((e) => e.originSrc);
      for (const e of group) {
        e.status = 'conflict';
        e.state = 'uncertain';
        if (e.caution === MISSING_BASE_CAUTION) {
          e.caution = '同刻发言无法判定先后，请人工核对。';
        } else {
          e.caution = appendCaution(e.caution, '同刻发言无法判定先后，请人工核对。');
        }
        e.citationSources.push(...peerSources);
      }
    }
  }

  // Stable deterministic sort across all permutations before assigning slots.
  entries.sort((a, b) => {
    const timeCmp = compareFiniteMs(a.originSrc.absTimeMs, b.originSrc.absTimeMs);
    if (timeCmp !== 0) return timeCmp;
    if (a.originSrc.meetingId !== b.originSrc.meetingId) {
      return a.originSrc.meetingId < b.originSrc.meetingId ? -1 : 1;
    }
    if (a.originSrc.row !== b.originSrc.row) return a.originSrc.row - b.originSrc.row;
    if (a.subjectKey !== b.subjectKey) return a.subjectKey < b.subjectKey ? -1 : 1;
    return a.scopeQualifier < b.scopeQualifier
      ? -1
      : a.scopeQualifier > b.scopeQualifier
        ? 1
        : 0;
  });

  const allStageAEntries = entries.map((e, idx) => finalizeEntry(e, idx + 1));

  // ==================== STAGE B: TOPIC PROJECTION ====================
  // Filter to entries with valid candidate refs (`row <= 5999`) BEFORE capping & assigning slots
  // so `entries[i].slot === candidates[i].slot` is strictly preserved (#7).
  const filteredStageB = allStageAEntries
    .filter((entry) => matchesTopic(entry, topicNormalized))
    .map((entry) => ({ entry, refs: toCandidateRefs(entry.citations) }))
    .filter((row) => row.refs.length > 0);

  const projectedEntries = filteredStageB.map((row, idx) => ({
    entry: { ...row.entry, slot: idx + 1 },
    refs: row.refs,
  }));

  const cappedRows = projectedEntries.slice(0, LINEAGE_MAX_SLOTS);
  const cappedEntries = cappedRows.map((row) => row.entry);
  const truncatedCount = Math.max(0, projectedEntries.length - LINEAGE_MAX_SLOTS);

  const candidates: LineageCandidateItem[] = cappedRows.map((row) => ({
    slot: row.entry.slot,
    status: row.entry.status,
    refs: row.refs,
    has_unverified_premise: row.entry.hasUnverifiedPremise,
    same_name_distinct_object: row.entry.sameNameDistinctObject,
  }));

  // ==================== MIDDLE-MEETING OMISSION DISCLOSURE ====================
  const omittedMiddleMeetingIds: string[] = [];
  if (canonicalMeetings.length >= 2 && catalogMeetings && catalogMeetings.length > 0) {
    const finiteStarts = canonicalMeetings
      .map((m) => m.startedAtMs)
      .filter((ms) => Number.isFinite(ms));
    if (finiteStarts.length >= 2) {
      const minStart = Math.min(...finiteStarts);
      const maxStart = Math.max(...finiteStarts);
      const candidatesOmitted = catalogMeetings
        .filter((m) => {
          if (selectedIdSet.has(m.id)) return false;
          if (m.status !== undefined && m.status !== 'ended') return false;
          if (m.source_mode !== undefined && m.source_mode !== 'live') return false;
          if (m.is_mock === true) return false;
          if (m.utterance_count !== undefined && m.utterance_count <= 0) return false;
          const ms = parseStrictIsoMs(m.started_at);
          return Number.isFinite(ms) && ms > minStart && ms < maxStart;
        })
        .map((m) => ({ id: m.id, ms: parseStrictIsoMs(m.started_at) }))
        .sort((a, b) => {
          const cmp = compareFiniteMs(a.ms, b.ms);
          return cmp !== 0 ? cmp : a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
        });

      const seenOmitted = new Set<string>();
      for (const row of candidatesOmitted) {
        if (seenOmitted.has(row.id)) continue;
        seenOmitted.add(row.id);
        omittedMiddleMeetingIds.push(row.id);
      }
    }
  }

  const selectedCount = canonicalMeetings.length;
  const omittedCount = omittedMiddleMeetingIds.length;
  const selectionDisclosure =
    omittedCount > 0
      ? `仅覆盖已选 ${selectedCount} 场会议，中间 ${omittedCount} 场会议未纳入核查，未补造中间撤回或衔接证据`
      : selectedCount >= 2
        ? `仅覆盖已选 ${selectedCount} 场会议，未选会议未纳入核查`
        : `仅覆盖已选 ${selectedCount} 场会议`;

  return {
    scopeKey,
    topicNormalized,
    selectedMeetingIds,
    selectedMeetingCount: selectedCount,
    omittedMiddleMeetingIds,
    omittedMiddleCount: omittedCount,
    middleMeetingsOmitted: omittedCount > 0,
    selectionDisclosure,
    truncatedCount,
    entries: cappedEntries,
    candidates,
    allStageAEntries,
  };
}
