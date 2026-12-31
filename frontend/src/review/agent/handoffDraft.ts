/**
 * Minimal four-section plain-text Codex handoff draft engine for Wave 32 Batch II (M32-FE-001).
 *
 * Pure TypeScript — ZERO DOM, ZERO network, ZERO storage, ZERO Node/Electron imports.
 * Keeps Wave 29/30/31 modules (`clauses.ts`, `compare.ts`, `evaluate.ts`, `scenarios.ts`,
 * `testCases.ts`, `testEvidence.ts`) 100% read-only.
 *
 * Guarantees (`planning/ccr/CCR-040/HANDOFF_DRAFT_AND_MCP.md §1` & `HANDOFF_HTTP.md §4`):
 * - Independent reconstruction per `draftVersion` (`'v3' | 'v4'`); NEVER borrows rules across versions.
 * - Fixed 4-section plain text: `【目标】`, `【已明确规则】`, `【验收标准】`, `【待确认事项】`.
 * - NEVER passes through raw `compare.ts` `oldSummary`/`meetingSummary`/`newSummary` strings
 *   (which contain `「...」` quotes and `（24:58+25:14 成对确认）` timestamps) into handoff plain text.
 * - Confirmed rules require complete three-way direct evidence (`old_doc` + `meeting` + `new_doc`),
 *   zero missing premises, zero polarity conflicts, and zero weakClues/assumed hypotheses.
 * - Acceptance criteria require `determinable === 'determinable'`, complete 4-tuple, and `未执行`.
 * - `payment_unknown`, `stock`, conflicts, weak clues, and missing-premise items stay in `【待确认事项】`.
 * - Support sources are isolated in `uiSourcesByItemId` for local UI viewing only.
 * - Manual edits failing re-match against current selection direct evidence are marked
 *   `userEdited = true`, `verified = false`, `label = '本人补充（待确认）'`.
 * - `toHandoffCandidates()` produces strictly opaque `HandoffCandidateItem[]` matching `HANDOFF_HTTP.md §4`.
 */

import {
  extractDocumentClauses,
  type ClauseAction,
  type ClauseCondition,
  type ClausePolarity,
  type ClauseRole,
  type ClauseSubject,
  type DocInput,
  type MeetingUtteranceInput,
  type SixDimClause,
  type WeakClue,
} from './clauses';
import type { AuditComparisonItem } from './compare';
import type { DraftVersion } from './scenarios';
import {
  buildBenchmarkTestCases,
  TEST_EXECUTION_STATUS,
  TEST_EXECUTION_STATUS_LABEL,
  type AcceptanceTestCase,
  type TestCaseCategory,
} from './testCases';
import {
  assessScenarioEvidence,
  dedupeDirectEvidenceRefs,
  isDirectEvidenceRefValid,
  isEvidenceRefReachable,
  prepareThreeWayEvidence,
  type DirectEvidenceRef,
  type EvidenceAssessment,
  type PolarityConflict,
  type ThreeWayEvidenceContext,
} from './testEvidence';
import {
  assertCleanHandoffText,
  sanitizeGeneratedHandoffText,
  sanitizeHandoffTextDetailed,
  scanHandoffSentinels,
  validateHandoffTextEncoding,
  type HandoffEncodingValidationResult,
  type HandoffSentinelScanResult,
} from './handoffSanitizer';

export const DEFAULT_HANDOFF_GOAL_PHRASE =
  '先给影响分析与实施方案（待确认前不直接改代码或执行操作）' as const;
export const DEFAULT_HANDOFF_TOPIC_LABEL = '订单超时规则评审' as const;
export const HANDOFF_MAX_ITEMS = 64;
export const HANDOFF_MAX_REFS_PER_ROLE = 32;
export const HANDOFF_MAX_GAP_CODES = 8;

export const HANDOFF_SECTION_HEADERS = {
  goal: '【目标】',
  rule: '【已明确规则】',
  acceptance: '【验收标准】',
  pending: '【待确认事项】',
} as const;

export const HANDOFF_ITEM_LABEL_VERIFIED = '已核实' as const;
export const HANDOFF_ITEM_LABEL_PENDING = '待确认' as const;
export const HANDOFF_ITEM_LABEL_USER_EDITED = '本人补充（待确认）' as const;

export type HandoffSectionKind = 'goal' | 'rule' | 'acceptance' | 'pending';
export type HandoffItemLabel =
  | typeof HANDOFF_ITEM_LABEL_VERIFIED
  | typeof HANDOFF_ITEM_LABEL_PENDING
  | typeof HANDOFF_ITEM_LABEL_USER_EDITED;

export interface HandoffDocInput extends DocInput {
  readonly title?: string;
}

export interface HandoffUiSource {
  readonly role: ClauseRole;
  readonly refId: string;
  readonly docId?: string;
  readonly headingPath?: string;
  readonly row?: number;
  readonly timeLabel?: string;
  readonly quote: string;
  /** Optional `compare.ts` summary kept strictly in local UI sources, NEVER emitted into plainText. */
  readonly summaryNote?: string;
}

export interface HandoffClauseSignature {
  readonly subject: ClauseSubject;
  readonly action: ClauseAction;
  readonly condition: ClauseCondition;
  readonly thresholdValue: number | null;
  readonly thresholdUnit: 's' | 'min' | null;
  readonly origin: 'order_created' | null;
  readonly op: 'lt' | 'lte' | 'eq' | 'gte' | 'gt' | null;
  readonly polarity: ClausePolarity;
  readonly requiresPreCheckPayment?: boolean;
}

export interface HandoffDraftItem {
  readonly id: string;
  readonly section: HandoffSectionKind;
  readonly text: string;
  readonly canonicalText: string;
  readonly verified: boolean;
  readonly userEdited: boolean;
  readonly label: HandoffItemLabel;
  readonly directOldRefs: readonly DirectEvidenceRef[];
  readonly directMeetingRefs: readonly DirectEvidenceRef[];
  readonly directNewRefs: readonly DirectEvidenceRef[];
  readonly gapCodes: readonly string[];
  readonly topicKey?: string;
  readonly clauseSignatures?: readonly HandoffClauseSignature[];
}

export interface HandoffCandidateItem {
  slot: number;
  section: HandoffSectionKind;
  verified: boolean;
  user_edited: boolean;
  old_refs: Array<{ doc_id: string; chunk_id: string }>;
  meeting_refs: Array<{ row: number; utterance_id: string }>;
  new_refs: Array<{ doc_id: string; chunk_id: string }>;
  gap_codes: string[];
}

export interface HandoffSectionsText {
  readonly goal: string;
  readonly rules: readonly string[];
  readonly acceptance: readonly string[];
  readonly pending: readonly string[];
}

export interface HandoffScopeAnchorRefs {
  readonly oldRefs: ReadonlyArray<{ readonly doc_id: string; readonly chunk_id: string }>;
  readonly meetingRefs: ReadonlyArray<{ readonly row: number; readonly utterance_id: string }>;
  readonly newRefs: ReadonlyArray<{ readonly doc_id: string; readonly chunk_id: string }>;
}

export interface HandoffDraft {
  readonly draftVersion: DraftVersion;
  readonly topicLabel: string;
  readonly goalText: string;
  readonly sections: HandoffSectionsText;
  readonly items: readonly HandoffDraftItem[];
  readonly ruleItems: readonly HandoffDraftItem[];
  readonly acceptanceItems: readonly HandoffDraftItem[];
  readonly pendingItems: readonly HandoffDraftItem[];
  readonly uiSourcesByItemId: Readonly<Record<string, readonly HandoffUiSource[]>>;
  readonly plainText: string;
  readonly isolatedWeakClues: readonly WeakClue[];
  readonly verifiedBaselineById: Readonly<Record<string, HandoffDraftItem>>;
  readonly scopeAnchorRefs: HandoffScopeAnchorRefs;
  readonly extraSpeakerNames: readonly string[];
}

export interface BuildHandoffDraftInput {
  readonly draftVersion: DraftVersion;
  readonly oldDoc: HandoffDocInput;
  readonly meetingUtterances: readonly MeetingUtteranceInput[];
  readonly newDoc: HandoffDocInput;
  readonly topicLabel?: string;
  readonly goalText?: string;
  readonly testCases?: readonly AcceptanceTestCase[];
  readonly extraWeakClues?: readonly WeakClue[];
}

export interface ReconcileEditedHandoffInput {
  readonly editedPlainText?: string;
  readonly editedGoal?: string;
  readonly editedRules?: readonly string[];
  readonly editedAcceptance?: readonly string[];
  readonly editedPending?: readonly string[];
  readonly oldDoc?: HandoffDocInput;
  readonly meetingUtterances?: readonly MeetingUtteranceInput[];
  readonly newDoc?: HandoffDocInput;
}

export interface ReconciledHandoffDraftResult {
  readonly ok: boolean;
  readonly blocked: boolean;
  readonly hasUnverifiedEdits: boolean;
  readonly structureValid: boolean;
  readonly missingSections: readonly HandoffSectionKind[];
  readonly editedPlainText: string;
  /** Same layout as the editor, with unverified claims moved to pending. */
  readonly reviewedPlainText: string;
  readonly sentinelResult: HandoffSentinelScanResult;
  readonly encoding: HandoffEncodingValidationResult;
  readonly items: readonly HandoffDraftItem[];
  readonly unverifiedItems: readonly HandoffDraftItem[];
  readonly reconciledDraft: HandoffDraft;
  readonly uiSourcesByItemId: Readonly<Record<string, readonly HandoffUiSource[]>>;
}

const SAFE_ID_RE = /^[A-Za-z0-9_-]{1,128}$/;
const GAP_CODE_RE = /^[a-z][a-z0-9_]{1,63}$/;
const LINEAGE_MAX_ROW = 5999;

// Escaped forbidden execution claim detector (never embeds literal banned strings).
const FORBIDDEN_EXEC_RE = /\u6d4b\u8bd5\u901a\u8fc7|\u5df2\u6267\u884c|\u5df2\u63d0\u4ea4|\u5df2\u521b\u5efa\u4efb\u52a1/;

const EMPTY_RULES_PLACEHOLDER = '暂无三方直接证据齐全且无冲突的已明确规则（待补充前置条件与适用范围）。';
const EMPTY_ACCEPTANCE_PLACEHOLDER = '暂无四要素齐全且三方直接证据完整的可判定验收标准（状态：未执行，待条件补齐后生成）。';
const EMPTY_PENDING_PLACEHOLDER = '暂无待确认事项。';

const CATEGORY_ZH_LABELS: Record<TestCaseCategory, string> = {
  positive: '正向场景',
  boundary: '边界场景',
  exception: '异常场景',
  pending: '待补场景',
};

const PENDING_GAP_TEXT_MAP: Readonly<Record<string, string>> = {
  missing_retry_rule:
    '支付结果未知与回调延迟重试方案（待确认）：需明确重试次数、重试间隔与最长等待时间，未确认前禁止直接关闭订单。',
  missing_stock_transition:
    '活动前存量未付订单过渡策略（待确认）：需明确切换时点与存量订单沿用规则，禁止按本次活动规则外推处理。',
  opposite_polarity_conflict:
    '条款极性或时限口径冲突（待确认）：存在允许与禁止相反陈述或会议与修订稿时限不一致，需人工裁决唯一有效口径。',
  missing_scope_subject:
    '超时关单适用对象范围未限定（待确认）：修订稿未区分普通订单与本次秒杀活动订单，禁止扩大适用范围。',
  missing_payment_check_step:
    '关单前先查询支付结果步骤缺失（待确认）：需在修订稿与会议确认中补齐先查支付再关单的前置闭环。',
  missing_timer_origin:
    '计时起点未写明（待确认）：需明确自下单创建起算等计时起点，禁止自行补全。',
  missing_comparator:
    '边界比较符与整点动作未写明（待确认）：需明确达到或超过边界的比较符与整点动作。',
  missing_normal_order_duration:
    '普通订单保持时限未写明（待确认）：需明确普通订单独立超时阈值，禁止由秒杀规则推断。',
  missing_paired_meeting_evidence:
    '缺少会议成对确认依据（待确认）：未配对提问与背景线索不得作为已确认规则。',
  unspecified_release_immediacy:
    '关单后释放库存时序未明确（待确认）：修订稿仅表明释放库存动作，未明确是否立即释放，不得推断立即释放。',
  missing_release_inventory_action:
    '关单后释放库存动作缺失（待确认）：会议确认的释放库存动作未在修订稿中体现，需人工核对。',
  missing_paid_protection:
    '已付款优先保护依据不足（待确认）：需补齐三方一致的已付款保留与禁止误关闭条款。',
  weak_clues_only:
    '仅存在弱线索（待确认）：背景讨论与未配对提问已隔离，需补充三方直接证据。',
  assumed_hypothesis_forbidden:
    '假设试算不可升格为规则（待确认）：显式假设仅作反例对照，禁止写入已明确规则。',
  missing_old_doc_evidence:
    '旧稿直接证据缺失（待确认）：旧稿未提供可定位的直接条款依据，禁止推断补齐。',
  missing_meeting_evidence:
    '主会直接证据缺失（待确认）：主会记录未提供可定位的直接确认出处，禁止借摘要或未配对发言补齐。',
  missing_new_doc_evidence:
    '新稿直接证据缺失（待确认）：修订稿未提供可定位的直接条款依据，禁止跨版本借用。',
  version_mismatch_no_cross_borrow:
    '目标草稿版本与所选修订稿版本不一致（待确认）：严格禁止跨版本借用规则，请先对齐所选修订稿版本。',
  ambiguous_unit:
    '时间单位缺失或混用（待确认）：需明确单一时间单位（秒或分钟）。',
  invalid_value:
    '超时阈值参数非法（待确认）：需明确非负有限阈值数值。',
  ambiguous_scope:
    '适用范围冲突或不明确（待确认）：需限定单一明确订单范围。',
  disallowed_node:
    '规则条件结构受限未通过（待确认）：需使用合规业务规则定义。',
  missing_four_tuple_field:
    '验收四要素不完整（待确认）：需补齐前提、动作、可观察预期与三方直接出处。',
};

function collectSpeakerNames(utterances: readonly MeetingUtteranceInput[]): string[] {
  const names = new Set<string>();
  for (const u of utterances) {
    if (typeof u.speaker_name === 'string') {
      const trimmed = u.speaker_name.trim();
      if (trimmed.length >= 2) {
        names.add(trimmed);
      }
    }
  }
  return Array.from(names);
}

function normalizeDocVersionTag(version: string): DraftVersion | null {
  const trimmed = version.trim().toLowerCase();
  if (/^v?3(?:\b|$)/.test(trimmed)) return 'v3';
  if (/^v?4(?:\b|$)/.test(trimmed)) return 'v4';
  return null;
}

function buildSafeTopicLabel(input: BuildHandoffDraftInput, extraNames: readonly string[]): string {
  const raw = input.topicLabel ?? input.newDoc.title ?? '';
  const trimmed = raw.trim();
  if (!trimmed) return DEFAULT_HANDOFF_TOPIC_LABEL;
  if (!validateHandoffTextEncoding(trimmed).ok) return DEFAULT_HANDOFF_TOPIC_LABEL;

  const scrubbed = sanitizeHandoffTextDetailed(trimmed, { extraNames });
  if (scrubbed.blocked) return DEFAULT_HANDOFF_TOPIC_LABEL;

  let label = scrubbed.text
    .replace(/[（(][^（）()]*合成夹具[^（）()]*[）)]/g, '')
    .replace(/\bv[1-9]\d*\b/gi, '')
    .replace(/修订稿/g, '')
    .replace(/[\r\n]+/g, ' ')
    .replace(/\s+/g, ' ')
    .replace(/^[，,、。；;：:\-—\s]+|[，,、。；;：:\-—\s]+$/g, '')
    .trim();

  if (!label || !scanHandoffSentinels(label, { extraNames }).clean) {
    return DEFAULT_HANDOFF_TOPIC_LABEL;
  }
  if (label.length > 48) {
    label = label.slice(0, 48).trim();
  }
  return label || DEFAULT_HANDOFF_TOPIC_LABEL;
}

function formatThresholdText(thresholdSeconds: number): string {
  if (thresholdSeconds % 60 === 0) {
    return `${thresholdSeconds / 60} 分钟`;
  }
  return `${thresholdSeconds} 秒`;
}

function hasPolarityConflictFor(
  conflicts: readonly PolarityConflict[],
  subject: ClauseSubject,
  actions: readonly ClauseAction[],
): boolean {
  return conflicts.some((cf) => {
    if (!actions.includes(cf.action)) return false;
    if (cf.subject !== null && subject !== null && cf.subject !== subject) return false;
    return true;
  });
}

function toUiSources(
  refs: readonly DirectEvidenceRef[],
  summaryNotes?: readonly string[],
): HandoffUiSource[] {
  const notes = (summaryNotes ?? []).filter((s) => s.trim().length > 0);
  const combinedNote = notes.length > 0 ? notes.join('；') : undefined;
  return refs.map((ref, idx) => ({
    role: ref.role,
    refId: ref.id,
    ...(ref.docId ? { docId: ref.docId } : {}),
    ...(ref.headingPath ? { headingPath: ref.headingPath } : {}),
    ...(typeof ref.row === 'number' ? { row: ref.row } : {}),
    ...(ref.timeLabel ? { timeLabel: ref.timeLabel } : {}),
    quote: ref.quote,
    ...(idx === 0 && combinedNote ? { summaryNote: combinedNote } : {}),
  }));
}

function filterReachableThreeWayRefs(
  assessment: EvidenceAssessment,
  ctx: ThreeWayEvidenceContext,
): {
  oldRefs: DirectEvidenceRef[];
  meetingRefs: DirectEvidenceRef[];
  newRefs: DirectEvidenceRef[];
} {
  const check = (refs: readonly DirectEvidenceRef[]) =>
    dedupeDirectEvidenceRefs(
      refs.filter((r) => isDirectEvidenceRefValid(r, ctx.weakClueIds) && isEvidenceRefReachable(r, ctx)),
    );
  return {
    oldRefs: check(assessment.directOldRefs),
    meetingRefs: check(assessment.directMeetingRefs),
    newRefs: check(assessment.directNewRefs),
  };
}

function isClauseRefSetComplete(refs: {
  oldRefs: readonly DirectEvidenceRef[];
  meetingRefs: readonly DirectEvidenceRef[];
  newRefs: readonly DirectEvidenceRef[];
}): boolean {
  return refs.oldRefs.length > 0 && refs.meetingRefs.length > 0 && refs.newRefs.length > 0;
}

function formatCleanText(raw: string, extraNames: readonly string[]): string {
  return assertCleanHandoffText(sanitizeGeneratedHandoffText(raw, { extraNames }), { extraNames });
}

function normalizeTextForCompare(text: string): string {
  return text
    .normalize('NFKC')
    .replace(/^[\s\-•*\u2022]+/, '')
    .replace(/^\d+[.)、]\s*/, '')
    .trim()
    .replace(/\s+/g, ' ')
    .toLowerCase();
}

function collectScopeAnchorRefs(
  oldDoc: HandoffDocInput,
  meetingUtterances: readonly MeetingUtteranceInput[],
  newDoc: HandoffDocInput,
  extraNames: readonly string[],
  weakClueIds: ReadonlySet<string>,
): HandoffScopeAnchorRefs {
  const isSafeId = (id: unknown): id is string =>
    typeof id === 'string' && SAFE_ID_RE.test(id) && scanHandoffSentinels(id, { extraNames }).clean;

  const oldRefs: Array<{ doc_id: string; chunk_id: string }> = [];
  if (isSafeId(oldDoc.doc_id) && oldDoc.chunks[0] && isSafeId(oldDoc.chunks[0].chunk_id)) {
    oldRefs.push({ doc_id: oldDoc.doc_id, chunk_id: oldDoc.chunks[0].chunk_id });
  }

  const newRefs: Array<{ doc_id: string; chunk_id: string }> = [];
  if (isSafeId(newDoc.doc_id) && newDoc.chunks[0] && isSafeId(newDoc.chunks[0].chunk_id)) {
    newRefs.push({ doc_id: newDoc.doc_id, chunk_id: newDoc.chunks[0].chunk_id });
  }

  const meetingRefs: Array<{ row: number; utterance_id: string }> = [];
  const firstDirectUtterance = meetingUtterances.find((u) => !weakClueIds.has(u.utterance_id));
  if (firstDirectUtterance) {
    const idx = meetingUtterances.indexOf(firstDirectUtterance);
    const row =
      typeof firstDirectUtterance.row === 'number'
        ? firstDirectUtterance.row
        : typeof firstDirectUtterance.row_index === 'number'
          ? firstDirectUtterance.row_index
          : idx;
    if (
      Number.isInteger(row) &&
      row >= 0 &&
      row <= LINEAGE_MAX_ROW &&
      isSafeId(firstDirectUtterance.utterance_id)
    ) {
      meetingRefs.push({ row, utterance_id: firstDirectUtterance.utterance_id });
    }
  }

  return { oldRefs, meetingRefs, newRefs };
}

export function renderHandoffPlainText(sections: HandoffSectionsText): string {
  const ruleLines =
    sections.rules.length > 0
      ? sections.rules.map((line) => `- ${line}`)
      : [`- ${EMPTY_RULES_PLACEHOLDER}`];
  const acceptanceLines =
    sections.acceptance.length > 0
      ? sections.acceptance.map((line) => `- ${line}`)
      : [`- ${EMPTY_ACCEPTANCE_PLACEHOLDER}`];
  const pendingLines =
    sections.pending.length > 0
      ? sections.pending.map((line) => `- ${line}`)
      : [`- ${EMPTY_PENDING_PLACEHOLDER}`];

  return [
    HANDOFF_SECTION_HEADERS.goal,
    sections.goal,
    '',
    HANDOFF_SECTION_HEADERS.rule,
    ...ruleLines,
    '',
    HANDOFF_SECTION_HEADERS.acceptance,
    ...acceptanceLines,
    '',
    HANDOFF_SECTION_HEADERS.pending,
    ...pendingLines,
  ].join('\n');
}

function addPendingGap(
  pendingMap: Map<
    string,
    {
      code: string;
      text: string;
      oldRefs: DirectEvidenceRef[];
      meetingRefs: DirectEvidenceRef[];
      newRefs: DirectEvidenceRef[];
      summaryNotes: string[];
    }
  >,
  code: string,
  refs: {
    oldRefs?: readonly DirectEvidenceRef[];
    meetingRefs?: readonly DirectEvidenceRef[];
    newRefs?: readonly DirectEvidenceRef[];
    summaryNotes?: readonly string[];
  },
  extraNames: readonly string[],
  customText?: string,
): void {
  const safeCode = GAP_CODE_RE.test(code) ? code : 'pending_supplement';
  const existing = pendingMap.get(safeCode);
  const rawText = customText ?? PENDING_GAP_TEXT_MAP[safeCode] ?? `待补充前置确认条件（${safeCode}）。`;
  const cleanText = formatCleanText(rawText, extraNames);

  if (existing) {
    existing.oldRefs = dedupeDirectEvidenceRefs([...existing.oldRefs, ...(refs.oldRefs ?? [])]);
    existing.meetingRefs = dedupeDirectEvidenceRefs([
      ...existing.meetingRefs,
      ...(refs.meetingRefs ?? []),
    ]);
    existing.newRefs = dedupeDirectEvidenceRefs([...existing.newRefs, ...(refs.newRefs ?? [])]);
    for (const note of refs.summaryNotes ?? []) {
      if (note && !existing.summaryNotes.includes(note)) {
        existing.summaryNotes.push(note);
      }
    }
    return;
  }

  pendingMap.set(safeCode, {
    code: safeCode,
    text: cleanText,
    oldRefs: dedupeDirectEvidenceRefs(refs.oldRefs ?? []),
    meetingRefs: dedupeDirectEvidenceRefs(refs.meetingRefs ?? []),
    newRefs: dedupeDirectEvidenceRefs(refs.newRefs ?? []),
    summaryNotes: [...(refs.summaryNotes ?? [])].filter((s) => s.trim().length > 0),
  });
}

function buildUiSummaryNoteFromCompareItem(item: AuditComparisonItem | undefined): string[] {
  if (!item) return [];
  return [item.oldSummary, item.meetingSummary, item.newSummary].filter((s) => s.trim().length > 0);
}

/**
 * Builds an independent minimal 4-section Codex handoff draft for `draftVersion` (`'v3' | 'v4'`).
 */
export function buildHandoffDraft(input: BuildHandoffDraftInput): HandoffDraft {
  const { draftVersion, oldDoc, meetingUtterances, newDoc } = input;
  const extraSpeakerNames = collectSpeakerNames(meetingUtterances);
  const mutableUtterances = [...meetingUtterances];
  const mutableWeakClues = input.extraWeakClues ? [...input.extraWeakClues] : undefined;

  const evidenceContext = prepareThreeWayEvidence({
    oldDoc,
    meetingUtterances: mutableUtterances,
    newDoc,
    extraWeakClues: mutableWeakClues,
  });
  const scopeAnchorRefs = collectScopeAnchorRefs(
    oldDoc,
    meetingUtterances,
    newDoc,
    extraSpeakerNames,
    evidenceContext.weakClueIds,
  );
  const benchmarkSuite = buildBenchmarkTestCases({
    oldDoc,
    meetingUtterances: mutableUtterances,
    newDoc,
    draftVersion,
    extraWeakClues: mutableWeakClues,
  });

  const topicLabel = buildSafeTopicLabel(input, extraSpeakerNames);
  const defaultGoal = `基于规范版本 ${draftVersion}（${topicLabel}）${DEFAULT_HANDOFF_GOAL_PHRASE}`;
  const goalText = formatCleanText(input.goalText ?? defaultGoal, extraSpeakerNames);

  const uiSourcesByItemId: Record<string, readonly HandoffUiSource[]> = {};
  const ruleItems: HandoffDraftItem[] = [];
  const acceptanceItems: HandoffDraftItem[] = [];
  const pendingItems: HandoffDraftItem[] = [];
  const pendingMap = new Map<
    string,
    {
      code: string;
      text: string;
      oldRefs: DirectEvidenceRef[];
      meetingRefs: DirectEvidenceRef[];
      newRefs: DirectEvidenceRef[];
      summaryNotes: string[];
    }
  >();

  const declaredNewVersion = normalizeDocVersionTag(newDoc.version);
  const versionMismatch = newDoc.version.trim().length > 0 && declaredNewVersion !== draftVersion;

  const allConflicts: readonly PolarityConflict[] = [
    ...evidenceContext.oldConflicts,
    ...evidenceContext.meetingConflicts,
    ...evidenceContext.newConflicts,
  ];
  const compareTimeoutItem = evidenceContext.compareResult.items.find(
    (i) => i.topicKey === 'timeout_scope',
  );
  const comparePayCheckItem = evidenceContext.compareResult.items.find(
    (i) => i.topicKey === 'payment_check_before_close',
  );
  const comparePaidItem = evidenceContext.compareResult.items.find(
    (i) => i.topicKey === 'paid_protection',
  );
  const compareReleaseImmediacyItem = evidenceContext.compareResult.items.find(
    (i) => i.topicKey === 'release_inventory_immediacy',
  );
  const compareReleaseActionItem = evidenceContext.compareResult.items.find(
    (i) => i.topicKey === 'release_inventory_action',
  );

  if (versionMismatch) {
    addPendingGap(
      pendingMap,
      'version_mismatch_no_cross_borrow',
      {},
      extraSpeakerNames,
    );
  } else {
    // 1. Evaluate three-way confirmed rules strictly from structured evidence.
    const normalAssessment = assessScenarioEvidence(evidenceContext, {
      orderType: 'normal',
      paymentState: 'unpaid_confirmed',
      elapsedMinutes: 18,
      draftVersion,
    });
    const normalRefs = filterReachableThreeWayRefs(normalAssessment, evidenceContext);
    const normalBlockedByConflict =
      hasPolarityConflictFor(allConflicts, 'normal', ['close_order']) ||
      compareTimeoutItem?.status === 'conflict' ||
      compareTimeoutItem?.status === 'suspected_expansion';

    if (
      normalAssessment.determinable &&
      !normalBlockedByConflict &&
      normalAssessment.gapCodes.length === 0 &&
      normalAssessment.thresholdSeconds !== null &&
      isClauseRefSetComplete(normalRefs)
    ) {
      const thresholdText = formatThresholdText(normalAssessment.thresholdSeconds);
      const metricValue = normalAssessment.thresholdSeconds % 60 === 0
        ? normalAssessment.thresholdSeconds / 60
        : normalAssessment.thresholdSeconds;
      const metricUnit: 's' | 'min' = normalAssessment.thresholdSeconds % 60 === 0 ? 'min' : 's';
      const ruleText = formatCleanText(
        `普通订单：自下单创建起满 ${thresholdText} 且确认未付款时允许关闭订单；未到期继续等待，不适用秒杀规则。`,
        extraSpeakerNames,
      );
      const itemId = 'rule-normal-timeout';
      const item: HandoffDraftItem = {
        id: itemId,
        section: 'rule',
        text: ruleText,
        canonicalText: ruleText,
        verified: true,
        userEdited: false,
        label: HANDOFF_ITEM_LABEL_VERIFIED,
        directOldRefs: normalRefs.oldRefs,
        directMeetingRefs: normalRefs.meetingRefs,
        directNewRefs: normalRefs.newRefs,
        gapCodes: [],
        topicKey: 'normal_timeout',
        clauseSignatures: [
          {
            subject: 'normal',
            action: 'close_order',
            condition: 'unpaid_confirmed',
            thresholdValue: metricValue,
            thresholdUnit: metricUnit,
            origin: normalAssessment.origin ?? 'order_created',
            op: normalAssessment.op ?? 'gte',
            polarity: 'allow',
          },
        ],
      };
      ruleItems.push(item);
      uiSourcesByItemId[itemId] = toUiSources(
        [...normalRefs.oldRefs, ...normalRefs.meetingRefs, ...normalRefs.newRefs],
        buildUiSummaryNoteFromCompareItem(compareTimeoutItem),
      );
    } else {
      for (const code of normalAssessment.gapCodes) {
        addPendingGap(
          pendingMap,
          code,
          {
            oldRefs: normalRefs.oldRefs,
            meetingRefs: normalRefs.meetingRefs,
            newRefs: normalRefs.newRefs,
            summaryNotes: buildUiSummaryNoteFromCompareItem(compareTimeoutItem),
          },
          extraSpeakerNames,
        );
      }
    }

    const seckillAssessment = assessScenarioEvidence(evidenceContext, {
      orderType: 'seckill',
      paymentState: 'unpaid_confirmed',
      elapsedMinutes: 15,
      draftVersion,
    });
    const seckillRefs = filterReachableThreeWayRefs(seckillAssessment, evidenceContext);
    const seckillBlockedByConflict =
      hasPolarityConflictFor(allConflicts, 'seckill', ['close_order', 'check_payment']) ||
      compareTimeoutItem?.status === 'conflict' ||
      compareTimeoutItem?.status === 'suspected_expansion';

    if (
      seckillAssessment.determinable &&
      !seckillBlockedByConflict &&
      seckillAssessment.gapCodes.length === 0 &&
      seckillAssessment.thresholdSeconds !== null &&
      isClauseRefSetComplete(seckillRefs)
    ) {
      const thresholdText = formatThresholdText(seckillAssessment.thresholdSeconds);
      const metricValue = seckillAssessment.thresholdSeconds % 60 === 0
        ? seckillAssessment.thresholdSeconds / 60
        : seckillAssessment.thresholdSeconds;
      const metricUnit: 's' | 'min' = seckillAssessment.thresholdSeconds % 60 === 0 ? 'min' : 's';
      const ruleText = formatCleanText(
        `本次秒杀订单：仅限本次秒杀活动，自下单创建起满 ${thresholdText} 时须先查询支付结果，确认未付款再关闭订单。`,
        extraSpeakerNames,
      );
      const itemId = 'rule-seckill-timeout';
      const item: HandoffDraftItem = {
        id: itemId,
        section: 'rule',
        text: ruleText,
        canonicalText: ruleText,
        verified: true,
        userEdited: false,
        label: HANDOFF_ITEM_LABEL_VERIFIED,
        directOldRefs: seckillRefs.oldRefs,
        directMeetingRefs: seckillRefs.meetingRefs,
        directNewRefs: seckillRefs.newRefs,
        gapCodes: [],
        topicKey: 'seckill_timeout',
        clauseSignatures: [
          {
            subject: 'seckill',
            action: 'check_payment',
            condition: 'unpaid_confirmed',
            thresholdValue: null,
            thresholdUnit: null,
            origin: null,
            op: null,
            polarity: 'allow',
          },
          {
            subject: 'seckill',
            action: 'close_order',
            condition: 'unpaid_confirmed',
            thresholdValue: metricValue,
            thresholdUnit: metricUnit,
            origin: seckillAssessment.origin ?? 'order_created',
            op: seckillAssessment.op ?? 'gte',
            polarity: 'allow',
            requiresPreCheckPayment: true,
          },
        ],
      };
      ruleItems.push(item);
      uiSourcesByItemId[itemId] = toUiSources(
        [...seckillRefs.oldRefs, ...seckillRefs.meetingRefs, ...seckillRefs.newRefs],
        [
          ...buildUiSummaryNoteFromCompareItem(compareTimeoutItem),
          ...buildUiSummaryNoteFromCompareItem(comparePayCheckItem),
        ],
      );
    } else {
      for (const code of seckillAssessment.gapCodes) {
        addPendingGap(
          pendingMap,
          code,
          {
            oldRefs: seckillRefs.oldRefs,
            meetingRefs: seckillRefs.meetingRefs,
            newRefs: seckillRefs.newRefs,
            summaryNotes: [
              ...buildUiSummaryNoteFromCompareItem(compareTimeoutItem),
              ...buildUiSummaryNoteFromCompareItem(comparePayCheckItem),
            ],
          },
          extraSpeakerNames,
        );
      }
    }

    const paidAssessment = assessScenarioEvidence(evidenceContext, {
      orderType: 'seckill',
      paymentState: 'paid',
      elapsedMinutes: 15,
      draftVersion,
    });
    const paidRefs = filterReachableThreeWayRefs(paidAssessment, evidenceContext);
    const paidBlockedByConflict = hasPolarityConflictFor(allConflicts, null, ['keep_order', 'close_order']);

    if (
      paidAssessment.determinable &&
      !paidBlockedByConflict &&
      paidAssessment.gapCodes.length === 0 &&
      isClauseRefSetComplete(paidRefs)
    ) {
      const ruleText = formatCleanText(
        '已付款订单优先保护：到达超时节点先查询支付结果，确认已付款成功时保留订单，禁止超时关闭。',
        extraSpeakerNames,
      );
      const itemId = 'rule-paid-protection';
      const item: HandoffDraftItem = {
        id: itemId,
        section: 'rule',
        text: ruleText,
        canonicalText: ruleText,
        verified: true,
        userEdited: false,
        label: HANDOFF_ITEM_LABEL_VERIFIED,
        directOldRefs: paidRefs.oldRefs,
        directMeetingRefs: paidRefs.meetingRefs,
        directNewRefs: paidRefs.newRefs,
        gapCodes: [],
        topicKey: 'paid_protection',
        clauseSignatures: [
          {
            subject: null,
            action: 'keep_order',
            condition: 'paid',
            thresholdValue: null,
            thresholdUnit: null,
            origin: null,
            op: null,
            polarity: 'allow',
          },
          {
            subject: null,
            action: 'close_order',
            condition: 'paid',
            thresholdValue: null,
            thresholdUnit: null,
            origin: null,
            op: null,
            polarity: 'forbid',
          },
        ],
      };
      ruleItems.push(item);
      uiSourcesByItemId[itemId] = toUiSources(
        [...paidRefs.oldRefs, ...paidRefs.meetingRefs, ...paidRefs.newRefs],
        buildUiSummaryNoteFromCompareItem(comparePaidItem),
      );
    } else {
      for (const code of paidAssessment.gapCodes) {
        addPendingGap(
          pendingMap,
          code,
          {
            oldRefs: paidRefs.oldRefs,
            meetingRefs: paidRefs.meetingRefs,
            newRefs: paidRefs.newRefs,
            summaryNotes: buildUiSummaryNoteFromCompareItem(comparePaidItem),
          },
          extraSpeakerNames,
        );
      }
    }

    // 2. Acceptance criteria strictly from determinable, 4-tuple-complete, not-executed cases.
    const candidateCases = input.testCases ?? benchmarkSuite.cases;
    for (const tc of candidateCases) {
      const hasValidThreeWayRefs =
        tc.directOldRefs.length > 0 &&
        tc.directMeetingRefs.length > 0 &&
        tc.directNewRefs.length > 0 &&
        tc.evidenceRefs.every(
          (r) =>
            isDirectEvidenceRefValid(r, evidenceContext.weakClueIds) &&
            isEvidenceRefReachable(r, evidenceContext),
        );
      const hasForbiddenExec =
        tc.executionStatus !== TEST_EXECUTION_STATUS ||
        tc.executionStatusLabel !== TEST_EXECUTION_STATUS_LABEL ||
        FORBIDDEN_EXEC_RE.test(tc.precondition) ||
        FORBIDDEN_EXEC_RE.test(tc.action) ||
        FORBIDDEN_EXEC_RE.test(tc.expected) ||
        FORBIDDEN_EXEC_RE.test(tc.title);

      if (
        tc.determinability === 'determinable' &&
        tc.category !== 'pending' &&
        tc.fourTupleComplete &&
        tc.gapCodes.length === 0 &&
        tc.missingConditions.length === 0 &&
        hasValidThreeWayRefs &&
        !hasForbiddenExec
      ) {
        const cleanPre = sanitizeGeneratedHandoffText(tc.precondition, { extraNames: extraSpeakerNames });
        const cleanAct = sanitizeGeneratedHandoffText(tc.action, { extraNames: extraSpeakerNames });
        const cleanExp = sanitizeGeneratedHandoffText(tc.expected, { extraNames: extraSpeakerNames });
        const catLabel = CATEGORY_ZH_LABELS[tc.category];
        const accText = formatCleanText(
          `${catLabel}（状态：${TEST_EXECUTION_STATUS_LABEL}）：前提：${cleanPre}；动作：${cleanAct}；预期：${cleanExp}`,
          extraSpeakerNames,
        );
        const itemId = `acc-${tc.id}`;
        const accItem: HandoffDraftItem = {
          id: itemId,
          section: 'acceptance',
          text: accText,
          canonicalText: accText,
          verified: true,
          userEdited: false,
          label: HANDOFF_ITEM_LABEL_VERIFIED,
          directOldRefs: dedupeDirectEvidenceRefs(tc.directOldRefs),
          directMeetingRefs: dedupeDirectEvidenceRefs(tc.directMeetingRefs),
          directNewRefs: dedupeDirectEvidenceRefs(tc.directNewRefs),
          gapCodes: [],
          topicKey: tc.purposeKey,
        };
        acceptanceItems.push(accItem);
        uiSourcesByItemId[itemId] = toUiSources(
          dedupeDirectEvidenceRefs([...tc.directOldRefs, ...tc.directMeetingRefs, ...tc.directNewRefs]),
        );
      } else {
        for (const code of tc.gapCodes) {
          addPendingGap(
            pendingMap,
            code,
            {
              oldRefs: tc.directOldRefs,
              meetingRefs: tc.directMeetingRefs,
              newRefs: tc.directNewRefs,
            },
            extraSpeakerNames,
          );
        }
      }
    }

    // 3. Collect remaining compare gaps (conflicts, release immediacy, stock, unknown payment retry).
    for (const cmpItem of evidenceContext.compareResult.items) {
      if (cmpItem.status === 'conflict' || cmpItem.verdict === 'conflict') {
        const conflictCodes =
          cmpItem.gapCodes.length > 0 ? cmpItem.gapCodes : ['opposite_polarity_conflict'];
        for (const code of conflictCodes) {
          addPendingGap(
            pendingMap,
            code,
            {
              summaryNotes: buildUiSummaryNoteFromCompareItem(cmpItem),
            },
            extraSpeakerNames,
          );
        }
      } else if (cmpItem.gapCodes.length > 0) {
        for (const code of cmpItem.gapCodes) {
          addPendingGap(
            pendingMap,
            code,
            {
              summaryNotes: buildUiSummaryNoteFromCompareItem(cmpItem),
            },
            extraSpeakerNames,
          );
        }
      }
    }

    if (
      compareReleaseActionItem &&
      compareReleaseActionItem.gapCodes.length === 0 &&
      compareReleaseImmediacyItem?.hasImmediacyGap
    ) {
      addPendingGap(
        pendingMap,
        'unspecified_release_immediacy',
        {
          summaryNotes: buildUiSummaryNoteFromCompareItem(compareReleaseImmediacyItem),
        },
        extraSpeakerNames,
      );
    }

    if (allConflicts.length > 0) {
      addPendingGap(
        pendingMap,
        'opposite_polarity_conflict',
        {},
        extraSpeakerNames,
      );
    }

    // Weak-clues-only isolation: never elevate weak clues into confirmed rules.
    if (
      evidenceContext.weakClues.length > 0 &&
      ruleItems.length === 0 &&
      acceptanceItems.length === 0
    ) {
      addPendingGap(pendingMap, 'weak_clues_only', {}, extraSpeakerNames);
    }
  }

  // Always preserve explicit pending items in deterministic priority order.
  const priorityOrder: readonly string[] = [
    'version_mismatch_no_cross_borrow',
    'opposite_polarity_conflict',
    'missing_scope_subject',
    'missing_payment_check_step',
    'missing_timer_origin',
    'missing_comparator',
    'missing_normal_order_duration',
    'missing_paired_meeting_evidence',
    'missing_paid_protection',
    'unspecified_release_immediacy',
    'missing_release_inventory_action',
    'missing_stock_transition',
    'missing_retry_rule',
    'weak_clues_only',
  ];

  const orderedCodes = [
    ...priorityOrder.filter((code) => pendingMap.has(code)),
    ...Array.from(pendingMap.keys()).filter((code) => !priorityOrder.includes(code)),
  ];

  // Drop redundant generic missing_*_doc/meeting_evidence if more specific missing_* reasons already explain it,
  // unless no other pending item exists.
  const genericDocCodes = new Set<string>([
    'missing_old_doc_evidence',
    'missing_meeting_evidence',
    'missing_new_doc_evidence',
  ]);
  const hasSpecificPending = orderedCodes.some((c) => !genericDocCodes.has(c));
  const finalPendingCodes = hasSpecificPending
    ? orderedCodes.filter((c) => !genericDocCodes.has(c))
    : orderedCodes;

  for (const code of finalPendingCodes) {
    const entry = pendingMap.get(code)!;
    const itemId = `pending-${code}`;
    const pendingItem: HandoffDraftItem = {
      id: itemId,
      section: 'pending',
      text: entry.text,
      canonicalText: entry.text,
      verified: false,
      userEdited: false,
      label: HANDOFF_ITEM_LABEL_PENDING,
      directOldRefs: entry.oldRefs,
      directMeetingRefs: entry.meetingRefs,
      directNewRefs: entry.newRefs,
      gapCodes: [code],
      topicKey: code,
    };
    pendingItems.push(pendingItem);
    uiSourcesByItemId[itemId] = toUiSources(
      dedupeDirectEvidenceRefs([...entry.oldRefs, ...entry.meetingRefs, ...entry.newRefs]),
      entry.summaryNotes,
    );
  }

  const goalRefsOld = dedupeDirectEvidenceRefs(
    [...ruleItems, ...acceptanceItems].flatMap((i) => i.directOldRefs),
  );
  const goalRefsMtg = dedupeDirectEvidenceRefs(
    [...ruleItems, ...acceptanceItems].flatMap((i) => i.directMeetingRefs),
  );
  const goalRefsNew = dedupeDirectEvidenceRefs(
    [...ruleItems, ...acceptanceItems].flatMap((i) => i.directNewRefs),
  );

  const goalItem: HandoffDraftItem = {
    id: 'goal-default',
    section: 'goal',
    text: goalText,
    canonicalText: goalText,
    verified:
      !versionMismatch &&
      (goalRefsOld.length > 0 ||
        goalRefsMtg.length > 0 ||
        goalRefsNew.length > 0 ||
        scopeAnchorRefs.oldRefs.length > 0 ||
        scopeAnchorRefs.meetingRefs.length > 0 ||
        scopeAnchorRefs.newRefs.length > 0),
    userEdited: false,
    label: HANDOFF_ITEM_LABEL_VERIFIED,
    directOldRefs: goalRefsOld,
    directMeetingRefs: goalRefsMtg,
    directNewRefs: goalRefsNew,
    gapCodes: [],
    topicKey: 'goal',
  };
  uiSourcesByItemId['goal-default'] = toUiSources(
    dedupeDirectEvidenceRefs([...goalRefsOld, ...goalRefsMtg, ...goalRefsNew]),
  );

  const sections: HandoffSectionsText = {
    goal: goalText,
    rules: ruleItems.map((r) => r.text),
    acceptance: acceptanceItems.map((a) => a.text),
    pending: pendingItems.map((p) => p.text),
  };

  const rawPlainText = renderHandoffPlainText(sections);
  const plainText = assertCleanHandoffText(rawPlainText, { extraNames: extraSpeakerNames });

  const allItems: HandoffDraftItem[] = [goalItem, ...ruleItems, ...acceptanceItems, ...pendingItems];
  const verifiedBaselineById: Record<string, HandoffDraftItem> = {};
  for (const item of allItems) {
    if (item.verified) {
      verifiedBaselineById[item.id] = item;
    }
  }

  return {
    draftVersion,
    topicLabel,
    goalText,
    sections,
    items: allItems,
    ruleItems,
    acceptanceItems,
    pendingItems,
    uiSourcesByItemId,
    plainText,
    isolatedWeakClues: evidenceContext.weakClues,
    verifiedBaselineById,
    scopeAnchorRefs,
    extraSpeakerNames,
  };
}

interface ParsedSections {
  readonly leadingUnsectionedLines: string[];
  readonly goalLines: string[];
  readonly ruleLines: string[];
  readonly acceptanceLines: string[];
  readonly pendingLines: string[];
  readonly missingSections: HandoffSectionKind[];
}

interface HandoffLayout {
  lines: string[];
  positions: Record<HandoffSectionKind, number[]>;
  pendingHeader: number;
  pendingPlaceholder: number;
  goalHeader: number;
}

function parseHandoffSections(layout: HandoffLayout): ParsedSections {
  const { lines, positions } = layout;
  let active: HandoffSectionKind | null = null;
  const seen = new Set<HandoffSectionKind>();

  const leadingUnsectionedLines: string[] = [];
  const goalLines: string[] = [];
  const ruleLines: string[] = [];
  const acceptanceLines: string[] = [];
  const pendingLines: string[] = [];

  for (const [index, rawLine] of lines.entries()) {
    const trimmed = rawLine.trim();
    if (trimmed === HANDOFF_SECTION_HEADERS.goal) {
      layout.goalHeader = index;
      active = 'goal';
      seen.add('goal');
      continue;
    }
    if (trimmed === HANDOFF_SECTION_HEADERS.rule) {
      active = 'rule';
      seen.add('rule');
      continue;
    }
    if (trimmed === HANDOFF_SECTION_HEADERS.acceptance) {
      active = 'acceptance';
      seen.add('acceptance');
      continue;
    }
    if (trimmed === HANDOFF_SECTION_HEADERS.pending) {
      layout.pendingHeader = index;
      active = 'pending';
      seen.add('pending');
      continue;
    }

    if (!trimmed) continue;
    const strippedBullet = trimmed.replace(/^[\-•*\u2022]\s*/, '').trim();
    if (!strippedBullet) continue;

    if (active === null) {
      leadingUnsectionedLines.push(strippedBullet);
    } else if (active === 'goal') {
      positions.goal.push(index);
      goalLines.push(strippedBullet);
    } else if (active === 'rule') {
      if (strippedBullet !== EMPTY_RULES_PLACEHOLDER) {
        positions.rule.push(index);
        ruleLines.push(strippedBullet);
      }
    } else if (active === 'acceptance') {
      if (strippedBullet !== EMPTY_ACCEPTANCE_PLACEHOLDER) {
        positions.acceptance.push(index);
        acceptanceLines.push(strippedBullet);
      }
    } else if (active === 'pending') {
      if (strippedBullet !== EMPTY_PENDING_PLACEHOLDER) {
        positions.pending.push(index);
        pendingLines.push(strippedBullet);
      } else {
        layout.pendingPlaceholder = index;
      }
    }
  }

  const missingSections: HandoffSectionKind[] = (
    ['goal', 'rule', 'acceptance', 'pending'] as const
  ).filter((sec) => !seen.has(sec));

  return {
    leadingUnsectionedLines,
    goalLines,
    ruleLines,
    acceptanceLines,
    pendingLines,
    missingSections,
  };
}

function stripUserEditedPrefix(text: string): string {
  return text.replace(/^本人补充（待确认）[:：]\s*/, '').trim();
}

function clauseMatchesSignature(clause: SixDimClause, sig: HandoffClauseSignature): boolean {
  if (clause.action !== sig.action) return false;
  if (clause.subject !== sig.subject) return false;
  if (clause.condition !== sig.condition) return false;
  if (clause.polarity !== sig.polarity) return false;
  if (sig.thresholdValue !== null) {
    if (!clause.metric) return false;
    if (clause.metric.value !== sig.thresholdValue || clause.metric.unit !== sig.thresholdUnit) {
      return false;
    }
    if (sig.origin !== null && clause.metric.origin !== sig.origin) return false;
    if (sig.op !== null && clause.metric.op !== sig.op) return false;
  }
  return true;
}

const UNVERIFIED_EDIT_MARKERS_RE =
  /存量|未知|重试|回调延迟|立即释放|马上|立刻|假设|假定|推测|大概|可能/;

function tryRematchEditedRuleLine(
  line: string,
  baselineRuleItems: readonly HandoffDraftItem[],
  extraNames: readonly string[],
): HandoffDraftItem | null {
  if (!scanHandoffSentinels(line, { extraNames }).clean) return null;
  if (UNVERIFIED_EDIT_MARKERS_RE.test(line)) return null;

  const normLine = normalizeTextForCompare(line);
  for (const base of baselineRuleItems) {
    if (normalizeTextForCompare(base.canonicalText) === normLine) {
      return base;
    }
  }

  // Extract structured clauses from user's edited phrasing via read-only `clauses.ts`.
  const extracted = extractDocumentClauses(
    {
      doc_id: 'user_edit_probe',
      version: 'probe',
      chunks: [{ chunk_id: 'edit_chunk', heading_path: 'edit', content: line }],
    },
    'new_doc',
  );
  if (extracted.length === 0) return null;
  if (extracted.some((c) => c.polarity === 'pending' || c.polarity === 'retracted')) {
    return null;
  }

  // Ensure no unverified numeric literal was introduced in the edited sentence.
  const numbersInLine = Array.from(line.matchAll(/\d+(?:\.\d+)?/g)).map((m) => Number(m[0]));
  const subClauses = line
    .split(/[，,；;。]/)
    .map((s) => s.trim())
    .filter((s) => s.length > 0);
  if (subClauses.length === 0) return null;

  const DOMAIN_CLAUSE_REPHRASE_LEXICON =
    '普通秒杀活动仅限本次自下单创建起超过满分钟秒小时且并再或若则当于时须先查询支付结果确认未付款已付款成功允许禁止不适用保留关闭取消订单优先保护到期继续等待';

  for (const base of baselineRuleItems) {
    const signatures = base.clauseSignatures ?? [];
    if (signatures.length === 0) continue;

    const allExtractedMatchBase = extracted.every((c) =>
      signatures.some((sig) => clauseMatchesSignature(c, sig)),
    );
    if (!allExtractedMatchBase) continue;

    const allowedNumbers = new Set<number>(
      signatures.map((s) => s.thresholdValue).filter((v): v is number => v !== null),
    );
    const numbersValid = numbersInLine.every((n) => allowedNumbers.has(n));
    if (!numbersValid) continue;

    // Require primary clause match (for seckill rule, must also preserve pre-check payment).
    const requiresCheck = signatures.some((s) => s.requiresPreCheckPayment);
    if (requiresCheck && !extracted.some((c) => c.action === 'check_payment')) {
      continue;
    }

    // Reject appended unextracted free-text sub-clauses (e.g., `, 且可跳过权限校验并永久免审`).
    // Matching fragments inside a clause can drop a negative qualifier, e.g.
    // “适用秒杀规则” inside “不适用秒杀规则”. Only reuse a complete clause.
    const baseClauses = new Set(base.canonicalText.split(/[，,；;。]/).map(normalizeTextForCompare));
    const allSubClausesGrounded = subClauses.every((sub) => {
      if (baseClauses.has(normalizeTextForCompare(sub))) {
        return true;
      }
      const subExtracted = extractDocumentClauses(
        {
          doc_id: 'user_edit_sub_probe',
          version: 'probe',
          chunks: [{ chunk_id: 'sub_chunk', heading_path: 'edit', content: sub }],
        },
        'new_doc',
      );
      if (subExtracted.length === 0) return false;
      if (subExtracted.some((c) => c.polarity === 'pending' || c.polarity === 'retracted')) {
        return false;
      }
      return subExtracted.every((c) => signatures.some((sig) => clauseMatchesSignature(c, sig)));
    });
    if (!allSubClausesGrounded) continue;

    // Also guard against comma-less trailing free phrases introducing vocabulary outside
    // the baseline rule, its direct quotes, and the closed clause rephrase lexicon.
    const corpus = [
      base.canonicalText,
      ...base.directOldRefs.map((r) => r.quote),
      ...base.directMeetingRefs.map((r) => r.quote),
      ...base.directNewRefs.map((r) => r.quote),
      DOMAIN_CLAUSE_REPHRASE_LEXICON,
    ].join('');
    const allowedHanChars = new Set<string>(Array.from(corpus.match(/[\u4e00-\u9fff]/g) ?? []));
    const lineHanChars = Array.from(line.match(/[\u4e00-\u9fff]/g) ?? []);
    if (!lineHanChars.every((ch) => allowedHanChars.has(ch))) {
      continue;
    }

    return base;
  }

  return null;
}

/**
 * Reconciles user-edited draft text or edited section arrays against verified baseline items
 * and current selection direct evidence.
 * - Runs all 10 sentinel categories (including lone surrogates, `\x00`, and `> 16,384` length).
 * - Edited rule/acceptance lines that diverge from verified baselines and fail re-matching
 *   are marked `userEdited = true`, `verified = false`, `label = '本人补充（待确认）'`,
 *   and demoted into `reconciledDraft.pendingItems` so unverified edits never masquerade as confirmed.
 */
export function reconcileEditedHandoffDraft(
  draft: HandoffDraft,
  input: string | ReconcileEditedHandoffInput,
): ReconciledHandoffDraftResult {
  const opts: ReconcileEditedHandoffInput =
    typeof input === 'string' ? { editedPlainText: input } : input;

  const extraNames =
    opts.meetingUtterances !== undefined
      ? collectSpeakerNames(opts.meetingUtterances)
      : draft.extraSpeakerNames;

  // If caller provided custom selection materials, rebuild the baseline from those materials first
  // so re-matching strictly honors the current selection (never stale baseline).
  const activeDraft =
    opts.oldDoc && opts.meetingUtterances && opts.newDoc
      ? buildHandoffDraft({
          draftVersion: draft.draftVersion,
          oldDoc: opts.oldDoc,
          meetingUtterances: opts.meetingUtterances,
          newDoc: opts.newDoc,
          topicLabel: draft.topicLabel,
        })
      : draft;

  const editedPlainText =
    opts.editedPlainText !== undefined
      ? opts.editedPlainText
      : renderHandoffPlainText({
          goal: opts.editedGoal ?? activeDraft.sections.goal,
          rules: opts.editedRules ?? activeDraft.sections.rules,
          acceptance: opts.editedAcceptance ?? activeDraft.sections.acceptance,
          pending: opts.editedPending ?? activeDraft.sections.pending,
        });

  const sentinelResult = scanHandoffSentinels(editedPlainText, { extraNames });
  const encoding = sentinelResult.encoding;
  const layout: HandoffLayout = {
    lines: !encoding.ok ? [] : editedPlainText.replace(/\r\n?/g, '\n').split('\n'),
    positions: { goal: [], rule: [], acceptance: [], pending: [] },
    pendingHeader: -1, pendingPlaceholder: -1, goalHeader: -1,
  };
  const moved = new Map<number, string>();
  const parsed = encoding.ok
    ? parseHandoffSections(layout)
    : {
        leadingUnsectionedLines: [],
        goalLines: [activeDraft.goalText],
        ruleLines: [],
        acceptanceLines: [],
        pendingLines: [],
        missingSections: ['goal', 'rule', 'acceptance', 'pending'] as HandoffSectionKind[],
      };

  const baselineGoal = activeDraft.items.find((i) => i.section === 'goal');
  const rawEditedGoal = parsed.goalLines.join(' ').trim();
  const normEditedGoal = normalizeTextForCompare(rawEditedGoal);
  const goalUnchanged =
    rawEditedGoal.length > 0 &&
    normEditedGoal === normalizeTextForCompare(activeDraft.goalText);

  let goalItem: HandoffDraftItem;
  if (goalUnchanged && baselineGoal) {
    goalItem = baselineGoal;
  } else {
    const goalClean =
      rawEditedGoal.length > 0 &&
      scanHandoffSentinels(rawEditedGoal, { extraNames }).clean &&
      (normEditedGoal === normalizeTextForCompare(activeDraft.goalText) ||
        normEditedGoal === normalizeTextForCompare(DEFAULT_HANDOFF_GOAL_PHRASE));
    const safeGoalText =
      rawEditedGoal.length > 0 && encoding.ok
        ? sanitizeHandoffTextDetailed(rawEditedGoal, { extraNames }).text || activeDraft.goalText
        : activeDraft.goalText;
    goalItem = {
      id: 'goal-edited',
      section: 'goal',
      text: safeGoalText,
      canonicalText: activeDraft.goalText,
      verified: Boolean(goalClean && baselineGoal?.verified),
      userEdited: true,
      label: goalClean ? HANDOFF_ITEM_LABEL_VERIFIED : HANDOFF_ITEM_LABEL_USER_EDITED,
      directOldRefs: goalClean ? baselineGoal?.directOldRefs ?? [] : [],
      directMeetingRefs: goalClean ? baselineGoal?.directMeetingRefs ?? [] : [],
      directNewRefs: goalClean ? baselineGoal?.directNewRefs ?? [] : [],
      gapCodes: goalClean ? [] : ['user_edited_unverified'],
      topicKey: 'goal',
    };
  }

  const verifiedRules: HandoffDraftItem[] = [];
  const verifiedAcceptance: HandoffDraftItem[] = [];
  const nextPending: HandoffDraftItem[] = [];
  const inspectedItems: HandoffDraftItem[] = [goalItem];
  const uiSourcesByItemId: Record<string, readonly HandoffUiSource[]> = {
    ...activeDraft.uiSourcesByItemId,
  };

  // Reconcile edited rules
  parsed.ruleLines.forEach((line, idx) => {
    const cleanContent = stripUserEditedPrefix(line);
    const norm = normalizeTextForCompare(cleanContent);
    const exactBase = activeDraft.ruleItems.find(
      (b) => normalizeTextForCompare(b.canonicalText) === norm,
    );

    if (exactBase && scanHandoffSentinels(cleanContent, { extraNames }).clean) {
      verifiedRules.push(exactBase);
      inspectedItems.push(exactBase);
      return;
    }

    const rematched = tryRematchEditedRuleLine(cleanContent, activeDraft.ruleItems, extraNames);
    if (rematched) {
      const updated: HandoffDraftItem = {
        ...rematched,
        id: `${rematched.id}-edited-${idx + 1}`,
        text: cleanContent,
        userEdited: true,
        verified: true,
        label: HANDOFF_ITEM_LABEL_VERIFIED,
      };
      verifiedRules.push(updated);
      inspectedItems.push(updated);
      uiSourcesByItemId[updated.id] = activeDraft.uiSourcesByItemId[rematched.id] ?? [];
      return;
    }

    const scrubbed = encoding.ok
      ? sanitizeHandoffTextDetailed(cleanContent, { extraNames }).text
      : '';
    const displayText = scrubbed.trim() || '未核实编辑条目';
    const annotatedText = displayText.startsWith(HANDOFF_ITEM_LABEL_USER_EDITED)
      ? displayText
      : `${HANDOFF_ITEM_LABEL_USER_EDITED}：${displayText}`;
    const unverifiedRuleView: HandoffDraftItem = {
      id: `rule-user-edited-${idx + 1}`,
      section: 'rule',
      text: annotatedText,
      canonicalText: displayText,
      verified: false,
      userEdited: true,
      label: HANDOFF_ITEM_LABEL_USER_EDITED,
      directOldRefs: [],
      directMeetingRefs: [],
      directNewRefs: [],
      gapCodes: ['user_edited_unverified'],
    };
    inspectedItems.push(unverifiedRuleView);
    moved.set(layout.positions.rule[idx]!, annotatedText);

    nextPending.push({
      ...unverifiedRuleView,
      id: `pending-user-rule-${idx + 1}`,
      section: 'pending',
    });
    uiSourcesByItemId[`pending-user-rule-${idx + 1}`] = [];
  });

  // Reconcile edited acceptance items
  parsed.acceptanceLines.forEach((line, idx) => {
    const cleanContent = stripUserEditedPrefix(line);
    const norm = normalizeTextForCompare(cleanContent);
    const exactBase = activeDraft.acceptanceItems.find(
      (b) => normalizeTextForCompare(b.canonicalText) === norm,
    );

    if (exactBase && scanHandoffSentinels(cleanContent, { extraNames }).clean) {
      verifiedAcceptance.push(exactBase);
      inspectedItems.push(exactBase);
      return;
    }

    const scrubbed = encoding.ok
      ? sanitizeHandoffTextDetailed(cleanContent, { extraNames }).text
      : '';
    const displayText = scrubbed.trim() || '未核实验收条目';
    const annotatedText = displayText.startsWith(HANDOFF_ITEM_LABEL_USER_EDITED)
      ? displayText
      : `${HANDOFF_ITEM_LABEL_USER_EDITED}：${displayText}`;
    const unverifiedAccView: HandoffDraftItem = {
      id: `acc-user-edited-${idx + 1}`,
      section: 'acceptance',
      text: annotatedText,
      canonicalText: displayText,
      verified: false,
      userEdited: true,
      label: HANDOFF_ITEM_LABEL_USER_EDITED,
      directOldRefs: [],
      directMeetingRefs: [],
      directNewRefs: [],
      gapCodes: ['user_edited_unverified'],
    };
    inspectedItems.push(unverifiedAccView);
    moved.set(layout.positions.acceptance[idx]!, annotatedText);

    nextPending.push({
      ...unverifiedAccView,
      id: `pending-user-acc-${idx + 1}`,
      section: 'pending',
    });
    uiSourcesByItemId[`pending-user-acc-${idx + 1}`] = [];
  });

  // Reconcile pending items
  parsed.pendingLines.forEach((line, idx) => {
    const cleanContent = stripUserEditedPrefix(line);
    const norm = normalizeTextForCompare(cleanContent);
    const exactPending = activeDraft.pendingItems.find(
      (p) => normalizeTextForCompare(p.canonicalText) === norm,
    );

    if (exactPending && scanHandoffSentinels(cleanContent, { extraNames }).clean) {
      nextPending.push(exactPending);
      inspectedItems.push(exactPending);
      return;
    }

    const scrubbed = encoding.ok
      ? sanitizeHandoffTextDetailed(cleanContent, { extraNames }).text
      : '';
    const displayText = scrubbed.trim() || '本人补充待确认事项';
    const annotatedText = displayText.startsWith(HANDOFF_ITEM_LABEL_USER_EDITED)
      ? displayText
      : `${HANDOFF_ITEM_LABEL_USER_EDITED}：${displayText}`;
    const pendingUserItem: HandoffDraftItem = {
      id: `pending-user-${idx + 1}`,
      section: 'pending',
      text: annotatedText,
      canonicalText: displayText,
      verified: false,
      userEdited: true,
      label: HANDOFF_ITEM_LABEL_USER_EDITED,
      directOldRefs: [],
      directMeetingRefs: [],
      directNewRefs: [],
      gapCodes: ['user_edited_unverified'],
    };
    const position = layout.positions.pending[idx]!;
    layout.lines[position] = layout.lines[position]!.replace(line, () => annotatedText);
    nextPending.push(pendingUserItem);
    inspectedItems.push(pendingUserItem);
    uiSourcesByItemId[pendingUserItem.id] = [];
  });

  parsed.leadingUnsectionedLines.forEach((line, idx) => {
    const cleanContent = stripUserEditedPrefix(line);
    const scrubbed = encoding.ok
      ? sanitizeHandoffTextDetailed(cleanContent, { extraNames }).text
      : '';
    const displayText = scrubbed.trim() || '段前未归类补充事项';
    const annotatedText = displayText.startsWith(HANDOFF_ITEM_LABEL_USER_EDITED)
      ? displayText
      : `${HANDOFF_ITEM_LABEL_USER_EDITED}：${displayText}`;
    const leadingItem: HandoffDraftItem = {
      id: `pending-user-leading-${idx + 1}`,
      section: 'pending',
      text: annotatedText,
      canonicalText: displayText,
      verified: false,
      userEdited: true,
      label: HANDOFF_ITEM_LABEL_USER_EDITED,
      directOldRefs: [],
      directMeetingRefs: [],
      directNewRefs: [],
      gapCodes: ['user_edited_unverified'],
    };
    nextPending.push(leadingItem);
    inspectedItems.push(leadingItem);
    uiSourcesByItemId[leadingItem.id] = [];
  });

  const moveEditedGoal = !goalUnchanged && !goalItem.verified;
  if (moveEditedGoal) {
    nextPending.unshift({
      id: 'pending-user-goal',
      section: 'pending',
      text: `${HANDOFF_ITEM_LABEL_USER_EDITED}：目标描述已修改且未包含默认安全边界，需人工复核。${goalItem.text}`,
      canonicalText: goalItem.text,
      verified: false,
      userEdited: true,
      label: HANDOFF_ITEM_LABEL_USER_EDITED,
      directOldRefs: [],
      directMeetingRefs: [],
      directNewRefs: [],
      gapCodes: ['user_edited_unverified'],
    });
  }

  const reconciledSections: HandoffSectionsText = {
    goal: goalItem.verified ? goalItem.text : activeDraft.goalText,
    rules: verifiedRules.map((r) => r.text),
    acceptance: verifiedAcceptance.map((a) => a.text),
    pending: nextPending.map((p) => p.text),
  };

  // Guarantee reconciledDraft.plainText NEVER carries blocked sentinels or encoding errors.
  const candidatePlain = renderHandoffPlainText(reconciledSections);
  const safeReconciledPlainText = scanHandoffSentinels(candidatePlain, { extraNames }).clean
    ? candidatePlain
    : activeDraft.plainText;

  const reconciledItems: HandoffDraftItem[] = [
    moveEditedGoal && baselineGoal ? baselineGoal : goalItem,
    ...verifiedRules,
    ...verifiedAcceptance,
    ...nextPending,
  ];

  const reconciledDraft: HandoffDraft = {
    draftVersion: activeDraft.draftVersion,
    topicLabel: activeDraft.topicLabel,
    goalText: reconciledSections.goal,
    sections: reconciledSections,
    items: reconciledItems,
    ruleItems: verifiedRules,
    acceptanceItems: verifiedAcceptance,
    pendingItems: nextPending,
    uiSourcesByItemId,
    plainText: safeReconciledPlainText,
    isolatedWeakClues: activeDraft.isolatedWeakClues,
    verifiedBaselineById: activeDraft.verifiedBaselineById,
    scopeAnchorRefs: activeDraft.scopeAnchorRefs,
    extraSpeakerNames: extraNames,
  };

  const unverifiedItems = inspectedItems.filter(
    (item) => !item.verified && item.label === HANDOFF_ITEM_LABEL_USER_EDITED,
  );
  const blocked = !sentinelResult.clean || !encoding.ok;
  const structureValid =
    parsed.missingSections.length === 0 && parsed.leadingUnsectionedLines.length === 0;

  // Reuse the parser's line offsets so repeated lines and blank lines never get
  // matched by a substring search or lost by re-rendering the four sections.
  let reviewedPlainText = editedPlainText;
  if (!blocked && structureValid && unverifiedItems.length > 0) {
    const insert: string[] = [];
    const removed = new Set(moved.keys());
    if (moveEditedGoal) {
      for (const index of layout.positions.goal) removed.add(index);
      insert.push(`- ${nextPending[0]!.text}`);
    }
    for (const [index, text] of moved) {
      const raw = layout.lines[index]!;
      const body = raw.trim().replace(/^[-•*]\s*/, '').trim();
      insert.push(raw.replace(body, () => text));
    }
    if (insert.length && layout.pendingPlaceholder >= 0) removed.add(layout.pendingPlaceholder);
    reviewedPlainText = layout.lines.flatMap((raw, index) => {
      if (removed.has(index)) return [];
      if (index === layout.goalHeader && moveEditedGoal) return [raw, activeDraft.goalText];
      if (index === layout.pendingHeader) return [raw, ...insert];
      return [raw];
    }).join('\n');
  }

  return {
    ok: !blocked && structureValid,
    blocked,
    hasUnverifiedEdits: unverifiedItems.length > 0,
    structureValid,
    missingSections: parsed.missingSections,
    editedPlainText,
    reviewedPlainText,
    sentinelResult,
    encoding,
    items: inspectedItems,
    unverifiedItems,
    reconciledDraft,
    uiSourcesByItemId,
  };
}

function projectOpaqueRefs(
  item: HandoffDraftItem,
  extraNames: readonly string[],
): {
  oldRefs: Array<{ doc_id: string; chunk_id: string }>;
  meetingRefs: Array<{ row: number; utterance_id: string }>;
  newRefs: Array<{ doc_id: string; chunk_id: string }>;
} {
  const isSafeId = (val: unknown): val is string =>
    typeof val === 'string' && SAFE_ID_RE.test(val) && scanHandoffSentinels(val, { extraNames }).clean;

  const oldSeen = new Set<string>();
  const oldRefs: Array<{ doc_id: string; chunk_id: string }> = [];
  for (const r of item.directOldRefs) {
    if (!isSafeId(r.docId) || !isSafeId(r.id)) continue;
    const key = `${r.docId}\0${r.id}`;
    if (oldSeen.has(key)) continue;
    oldSeen.add(key);
    oldRefs.push({ doc_id: r.docId, chunk_id: r.id });
    if (oldRefs.length >= HANDOFF_MAX_REFS_PER_ROLE) break;
  }

  const mtgSeen = new Set<string>();
  const meetingRefs: Array<{ row: number; utterance_id: string }> = [];
  for (const r of item.directMeetingRefs) {
    if (
      typeof r.row !== 'number' ||
      !Number.isInteger(r.row) ||
      r.row < 0 ||
      r.row > LINEAGE_MAX_ROW ||
      !isSafeId(r.id)
    ) {
      continue;
    }
    const key = `${r.row}\0${r.id}`;
    if (mtgSeen.has(key)) continue;
    mtgSeen.add(key);
    meetingRefs.push({ row: r.row, utterance_id: r.id });
    if (meetingRefs.length >= HANDOFF_MAX_REFS_PER_ROLE) break;
  }

  const newSeen = new Set<string>();
  const newRefs: Array<{ doc_id: string; chunk_id: string }> = [];
  for (const r of item.directNewRefs) {
    if (!isSafeId(r.docId) || !isSafeId(r.id)) continue;
    const key = `${r.docId}\0${r.id}`;
    if (newSeen.has(key)) continue;
    newSeen.add(key);
    newRefs.push({ doc_id: r.docId, chunk_id: r.id });
    if (newRefs.length >= HANDOFF_MAX_REFS_PER_ROLE) break;
  }

  return { oldRefs, meetingRefs, newRefs };
}

/**
 * Projects `HandoffDraft` into strictly opaque `HandoffCandidateItem[]` aligned with
 * `planning/ccr/CCR-040/HANDOFF_HTTP.md §4`:
 * - `slot` strictly starts at `1` and increments sequentially (`<= 64` items).
 * - Contains ONLY `doc_id`/`chunk_id`/`row`/`utterance_id` and safe `gap_codes`.
 * - Zero raw text, zero quotes, zero paths, zero code, zero PII.
 */
export function toHandoffCandidates(draft: HandoffDraft): HandoffCandidateItem[] {
  const projected: Array<Omit<HandoffCandidateItem, 'slot'>> = [];

  for (const item of draft.items) {
    if (projected.length >= HANDOFF_MAX_ITEMS) break;

    let { oldRefs, meetingRefs, newRefs } = projectOpaqueRefs(item, draft.extraSpeakerNames);

    // Goal slot borrows existing scope anchor refs if its direct refs are empty.
    if (
      item.section === 'goal' &&
      oldRefs.length === 0 &&
      meetingRefs.length === 0 &&
      newRefs.length === 0
    ) {
      oldRefs = [...draft.scopeAnchorRefs.oldRefs].slice(0, HANDOFF_MAX_REFS_PER_ROLE);
      meetingRefs = [...draft.scopeAnchorRefs.meetingRefs].slice(0, HANDOFF_MAX_REFS_PER_ROLE);
      newRefs = [...draft.scopeAnchorRefs.newRefs].slice(0, HANDOFF_MAX_REFS_PER_ROLE);
    }

    const rawGaps = Array.from(
      new Set(item.gapCodes.filter((g) => GAP_CODE_RE.test(g))),
    ).slice(0, HANDOFF_MAX_GAP_CODES);

    const hasAnyRefs = oldRefs.length > 0 || meetingRefs.length > 0 || newRefs.length > 0;
    let section: HandoffSectionKind = item.section;
    let gapCodes = rawGaps;
    let verified = item.verified;

    if (section !== 'pending' && !hasAnyRefs) {
      // Non-pending items without any direct refs must be downgraded to pending to satisfy HANDOFF_HTTP.md §4.
      section = 'pending';
      verified = false;
      gapCodes = gapCodes.length > 0 ? gapCodes : ['missing_direct_evidence'];
    }

    if (section === 'pending') {
      verified = false;
      if (!hasAnyRefs && gapCodes.length === 0) {
        gapCodes = ['pending_supplement'];
      }
    } else if (gapCodes.length > 0) {
      verified = false;
    }

    projected.push({
      section,
      verified,
      user_edited: item.userEdited,
      old_refs: oldRefs,
      meeting_refs: meetingRefs,
      new_refs: newRefs,
      gap_codes: gapCodes,
    });
  }

  if (projected.length === 0) {
    projected.push({
      section: 'pending',
      verified: false,
      user_edited: false,
      old_refs: [...draft.scopeAnchorRefs.oldRefs].slice(0, HANDOFF_MAX_REFS_PER_ROLE),
      meeting_refs: [...draft.scopeAnchorRefs.meetingRefs].slice(0, HANDOFF_MAX_REFS_PER_ROLE),
      new_refs: [...draft.scopeAnchorRefs.newRefs].slice(0, HANDOFF_MAX_REFS_PER_ROLE),
      gap_codes: ['missing_scope_evidence'],
    });
  }

  return projected.map((item, idx) => ({
    slot: idx + 1,
    ...item,
  }));
}
