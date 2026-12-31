/**
 * Wave 30 Batch IV restricted-template practice quiz builder (`M30-FE-004`).
 *
 * Strictly implements `planning/ccr/CCR-038/COACH_RULES.md §3`:
 * - Zero LLM calls, zero `localStorage` access, zero network calls, zero J4 reads/writes.
 * - Scorable cards are strictly limited to 3 local templates:
 *   1. `payment_callback` (支付回调延迟 / 先查支付再关单)
 *   2. `inventory_lock` (库存锁定 / 关单成功后释放)
 *   3. `scope_applicability` (适用活动范围 / 秒杀 vs 普通订单时限)
 * - Only direct verified `state === 'current'` && `status === 'active'` items with zero
 *   `caution`, zero `hasUnverifiedPremise`, zero `sameNameDistinctObject`, and non-`questionOnly`
 *   may be scored.
 * - Same-source invariant (`L-3`): prompt, options, correct index, and explanation bind to the
 *   exact same `(meeting_id, utterance_id)` evidence citations.
 * - All 3 counterexample classes (`no_source`, `multiple_answers`, `source_withdrawn`) plus
 *   `uncertain_or_caution` / `question_only` / `unsupported_template` force `readonly_no_score`.
 */

import type { StudySourceUtterance } from '../../agent/bookmarkAdapter';
import type { LineageBuildResult, LineageCitation, LineageTimelineEntry } from './lineage';

export type QuizTemplateId = 'payment_callback' | 'inventory_lock' | 'scope_applicability';
export type QuizMode = 'scorable' | 'readonly_no_score';
export type QuizReadonlyReason =
  | 'no_source'
  | 'multiple_answers'
  | 'source_withdrawn'
  | 'uncertain_or_caution'
  | 'question_only'
  | 'unsupported_template';

export interface QuizEvidenceRef {
  meeting_id: string;
  meeting_title: string;
  segment_id?: string;
  row: number;
  utterance_id: string;
  speaker_name: string;
  start_ms: number;
  text: string;
}

export interface QuizCard {
  id: string;
  mode: QuizMode;
  scorable: boolean;
  templateId: QuizTemplateId | null;
  readonlyReason: QuizReadonlyReason | null;
  title: string;
  question: string;
  options: string[];
  correctIndex: number | null;
  sameSourceExplanation: string;
  gapExplanation: string | null;
  evidenceRefs: QuizEvidenceRef[];
}

export interface QuizFeedback {
  scored: boolean;
  isCorrect: boolean | null;
  heading: string;
  explanation: string;
  evidenceRefs: QuizEvidenceRef[];
}

export interface BuildStudyQuizCardParams {
  studyUtterance: StudySourceUtterance | null;
  requiresExplicitPickPending?: boolean;
  lineageResult: LineageBuildResult | null;
}

const PAYMENT_CALLBACK_RE = /支付回调|回调延迟|先查支付|查询支付|支付状态.*关单|误关单/;
const INVENTORY_LOCK_RE = /库存锁定|锁库存|锁定库存|释放库存|释放锁定库存|回滚库存/;
// Match the premise, action and ordering in one original statement. A topic
// word, even in a current decision, is not evidence for a template answer.
const PAYMENT_SEQUENCE_RE =
  /(?:支付)?回调(?:延迟|未到达?|尚未收到|未回传|还没到)(?:时|的情况下)?[,，]?(?:应当|应该|须|应|必须)?先(?:主动)?(?:查(?:询)?|核实|确认)(?:支付|付款)(?:状态|结果)?[,，]?(?:确认未(?:支付|付款|付)[后,，]*)?(?:再|然后|之后|后)(?:执行)?(?:关单|关闭订单)(?:[。;；!！]|$)/;
const INVENTORY_SEQUENCE_RE =
  /(?:关单|关闭订单|订单关闭|取消订单|订单取消|取消)(?:成功|完成)(?:之)?后[,，]?(?:才可|才能|才|应|再|立即|马上)?释放(?:已?锁定(?:的)?)?库存(?:[。;；!！]|$)/;
const CONTRARY_ACTION_RE = /不要|不应|禁止|不得|不可|不再|无需|不用|不查|不释放|跳过|省略|提前|直接关单|直接关闭|永久保留|撤回|取消了|并非|不是/;
const SCOPE_APPLICABILITY_RE =
  /秒杀|普通|全量|常规|新客|老客|会员|非会员|适用|付款时限|支付时限|超时时限/;
const QUESTION_ONLY_RE = /[？?]$|(?:是否|吗|呢|么|要不要|能不能|如何|怎么)$/;
const TENTATIVE_TEXT_RE = /如果|假设|假如|待确认|待审批|审批中|未获批|未确认|待定|提议|建议/;

function citationToEvidenceRef(c: LineageCitation, segmentId?: string): QuizEvidenceRef {
  return {
    meeting_id: c.meeting_id,
    meeting_title: c.meeting_title,
    ...(segmentId ? { segment_id: segmentId } : {}),
    row: c.row,
    utterance_id: c.utterance_id,
    speaker_name: c.speaker_name,
    start_ms: c.start_ms,
    text: c.text,
  };
}

function utteranceToEvidenceRef(u: StudySourceUtterance): QuizEvidenceRef {
  return {
    meeting_id: u.meetingId,
    meeting_title: u.meetingTitle,
    segment_id: u.segmentId,
    row: u.row,
    utterance_id: u.utteranceId,
    speaker_name: u.speakerName,
    start_ms: u.startMs,
    text: u.text,
  };
}

function dedupeEvidenceRefs(refs: readonly QuizEvidenceRef[]): QuizEvidenceRef[] {
  const seen = new Set<string>();
  const out: QuizEvidenceRef[] = [];
  for (const ref of refs) {
    const k = `${ref.meeting_id}\0${ref.row}\0${ref.utterance_id}`;
    if (seen.has(k)) continue;
    seen.add(k);
    out.push(ref);
  }
  return out;
}

function makeReadonlyCard(params: {
  id: string;
  reason: QuizReadonlyReason;
  title: string;
  gapExplanation: string;
  evidenceRefs: QuizEvidenceRef[];
}): QuizCard {
  return {
    id: params.id,
    mode: 'readonly_no_score',
    scorable: false,
    templateId: null,
    readonlyReason: params.reason,
    title: params.title,
    question: params.title,
    options: [],
    correctIndex: null,
    sameSourceExplanation: params.gapExplanation,
    gapExplanation: params.gapExplanation,
    evidenceRefs: dedupeEvidenceRefs(params.evidenceRefs),
  };
}

function entryMatchesUtterance(entry: LineageTimelineEntry, u: StudySourceUtterance): boolean {
  return entry.citations.some(
    (c) => c.meeting_id === u.meetingId && c.utterance_id === u.utteranceId,
  );
}

/**
 * Deterministically builds a single ephemeral quiz card from an explicitly selected
 * bookmarked utterance and the already-computed full-selection lineage result.
 */
export function buildStudyQuizCard(params: BuildStudyQuizCardParams): QuizCard {
  const { studyUtterance, requiresExplicitPickPending = false, lineageResult } = params;

  if (
    !studyUtterance ||
    requiresExplicitPickPending ||
    !studyUtterance.meetingId ||
    !studyUtterance.utteranceId ||
    !studyUtterance.text.trim() ||
    !lineageResult ||
    !lineageResult.selectedMeetingIds.includes(studyUtterance.meetingId)
  ) {
    return makeReadonlyCard({
      id: 'quiz-no-source',
      reason: 'no_source',
      title: '缺少可核对的已选原句（只读不判分）',
      gapExplanation: requiresExplicitPickPending
        ? '当前收藏段包含多条或合并发言，需先显式点选单条原句后方可生成复习题。'
        : '当前未找到可核对的已选会议定稿原句，无法进行对错判分。',
      evidenceRefs: studyUtterance ? [utteranceToEvidenceRef(studyUtterance)] : [],
    });
  }

  const baseId = `quiz-${studyUtterance.meetingId}-${studyUtterance.segmentId}-${studyUtterance.utteranceId}`;
  const stageAPool = lineageResult.allStageAEntries;
  const directMatches = stageAPool.filter((e) => entryMatchesUtterance(e, studyUtterance));
  const selfRef = utteranceToEvidenceRef(studyUtterance);

  if (directMatches.length === 0) {
    const trimmed = studyUtterance.text.trim();
    if (QUESTION_ONLY_RE.test(trimmed)) {
      return makeReadonlyCard({
        id: `${baseId}-qonly`,
        reason: 'question_only',
        title: '仅属疑问句，尚无定论（只读不判分）',
        gapExplanation: '该原句仅为讨论提问，未形成可评分的当前有效决策，仅供只读核对。',
        evidenceRefs: [selfRef],
      });
    }
    if (TENTATIVE_TEXT_RE.test(trimmed)) {
      return makeReadonlyCard({
        id: `${baseId}-uncertain`,
        reason: 'uncertain_or_caution',
        title: '含待核或未确认表述（只读不判分）',
        gapExplanation: '该原句包含条件、提议或待确认表述，未构成唯一当前有效依据，禁用对错判分。',
        evidenceRefs: [selfRef],
      });
    }
    return makeReadonlyCard({
      id: `${baseId}-nosrc`,
      reason: 'no_source',
      title: '无对应有效决策依据（只读不判分）',
      gapExplanation: '未在全选区时间线中匹配到该原句对应的有效决策记录，已降级为只读核对。',
      evidenceRefs: [selfRef],
    });
  }

  const allMatchRefs = dedupeEvidenceRefs([
    selfRef,
    ...directMatches.flatMap((e) => [
      ...e.citations.map((c) => citationToEvidenceRef(c, c.utterance_id === studyUtterance.utteranceId ? studyUtterance.segmentId : undefined)),
      ...(e.endedBy ? [citationToEvidenceRef(e.endedBy)] : []),
    ]),
  ]);

  // Counterexample 3: withdrawn or superseded in Stage A lifecycle (never resurrects!).
  const withdrawnOrSuperseded = directMatches.find(
    (e) =>
      e.status === 'withdrawn' ||
      e.status === 'superseded' ||
      e.state === 'withdrawn' ||
      e.state === 'superseded',
  );
  if (withdrawnOrSuperseded) {
    return makeReadonlyCard({
      id: `${baseId}-withdrawn`,
      reason: 'source_withdrawn',
      title: '原依据已撤回或被替代（只读不判分）',
      gapExplanation:
        withdrawnOrSuperseded.status === 'withdrawn'
          ? '该条依据已在全选区生命周期中被后续发言撤回，不得作为当前标准答案判分。'
          : '该条依据已在全选区生命周期中被后续新决定替代，仅供历史回溯核对。',
      evidenceRefs: allMatchRefs,
    });
  }

  // Counterexample 2: multiple competing answers, same-name distinct-object, or same-instant conflict.
  const distinctActiveValues = new Set(
    directMatches.map((e) => `${e.scopeQualifier}\0${e.valueText}`),
  );
  const hasConflictOrSameName = directMatches.some(
    (e) => e.sameNameDistinctObject || e.status === 'conflict',
  );
  if (hasConflictOrSameName || distinctActiveValues.size >= 2) {
    return makeReadonlyCard({
      id: `${baseId}-multi`,
      reason: 'multiple_answers',
      title: '存在多个可接受答案或未消解冲突（只读不判分）',
      gapExplanation:
        '当前议题存在同名异对象、同刻冲突或多条并行结论，无法确立唯一标准答案，禁用对错判分。',
      evidenceRefs: allMatchRefs,
    });
  }

  // Check question-only guard across ALL matching entries (never just directMatches[0]).
  if (
    directMatches.some((e) => e.questionOnly) ||
    QUESTION_ONLY_RE.test(studyUtterance.text.trim())
  ) {
    return makeReadonlyCard({
      id: `${baseId}-qonly`,
      reason: 'question_only',
      title: '仅属疑问句，尚无定论（只读不判分）',
      gapExplanation: '该条记录仅属提问，尚未形成正式确认结论，仅供只读核对。',
      evidenceRefs: allMatchRefs,
    });
  }

  // Check uncertain / caution / unverified premise / multi-detached ambiguity across ALL matching entries.
  const uncertainMatch = directMatches.find(
    (e) =>
      e.state !== 'current' ||
      e.status !== 'active' ||
      Boolean(e.caution) ||
      e.hasUnverifiedPremise ||
      e.multiDetachedAmbiguous,
  );
  if (uncertainMatch) {
    return makeReadonlyCard({
      id: `${baseId}-uncertain`,
      reason: 'uncertain_or_caution',
      title: '待复核条目暂不支持评分（只读不判分）',
      gapExplanation:
        uncertainMatch.caution ??
        '该条目状态并非无保留的当前有效结论（含待核条件或未确认前提），禁用对错判分。',
      evidenceRefs: allMatchRefs,
    });
  }

  const entry = directMatches[0]!;

  // Strict single-source direct evidence list matching `sameSourceExplanation` (`L-3`).
  const scorableRefs = dedupeEvidenceRefs([selfRef]);

  const statement = studyUtterance.text.normalize('NFKC').replace(/\s/g, '');
  const unsupportedOrder = CONTRARY_ACTION_RE.test(statement) || TENTATIVE_TEXT_RE.test(statement);

  // Template 1: payment_callback (polarity guard: never score inverted "不查支付直接关单" as opposite rule)
  if (PAYMENT_CALLBACK_RE.test(statement)) {
    if (unsupportedOrder || !PAYMENT_SEQUENCE_RE.test(statement)) {
      return makeReadonlyCard({
        id: `${baseId}-payment-polarity`,
        reason: 'uncertain_or_caution',
        title: '支付核对顺序缺少明确依据（只读不判分）',
        gapExplanation:
          '原句未明确支持回调延迟时先查支付再关单，请对照原话确认。',
        evidenceRefs: scorableRefs,
      });
    }
    const scopePrefix = entry.scopeQualifier ? `在「${entry.scopeQualifier}」场景下，` : '';
    return {
      id: `${baseId}-payment_callback`,
      mode: 'scorable',
      scorable: true,
      templateId: 'payment_callback',
      readonlyReason: null,
      title: '支付回调延迟处理',
      question: `${scopePrefix}支付回调延迟时，会议确定的处理顺序是什么？`,
      options: [
        '先查询支付状态，再处理关单',
        '不查询支付状态，直接立即关闭订单',
        '跳过核对，直接将订单标记为已支付',
      ],
      correctIndex: 0,
      sameSourceExplanation: `依据原句（${studyUtterance.meetingTitle} · ${studyUtterance.speakerName}）：「${studyUtterance.text}」。先核实支付状态，再处理关单。`,
      gapExplanation: null,
      evidenceRefs: scorableRefs,
    };
  }

  // Template 2: inventory_lock (polarity guard: never score premature release / permanent lock as opposite rule)
  if (INVENTORY_LOCK_RE.test(statement)) {
    if (unsupportedOrder || !INVENTORY_SEQUENCE_RE.test(statement)) {
      return makeReadonlyCard({
        id: `${baseId}-inventory-polarity`,
        reason: 'uncertain_or_caution',
        title: '库存释放顺序缺少明确依据（只读不判分）',
        gapExplanation:
          '原句未明确支持关单或取消成功后释放库存，请对照原话确认。',
        evidenceRefs: scorableRefs,
      });
    }
    const scopePrefix = entry.scopeQualifier ? `在「${entry.scopeQualifier}」场景下，` : '';
    return {
      id: `${baseId}-inventory_lock`,
      mode: 'scorable',
      scorable: true,
      templateId: 'inventory_lock',
      readonlyReason: null,
      title: '库存锁定与释放时机',
      question: `${scopePrefix}关于锁定库存的释放时机，哪项做法与已确认会议依据一致？`,
      options: [
        '在发起关单请求之前提前释放锁定库存',
        '仅在订单确认关闭/取消成功后释放锁定库存',
        '关单成功后仍永久保留锁定库存不释放',
      ],
      correctIndex: 1,
      sameSourceExplanation: `依据原句（${studyUtterance.meetingTitle} · ${studyUtterance.speakerName}）：「${studyUtterance.text}」。释放锁定库存必须以关单/取消成功为前提。`,
      gapExplanation: null,
      evidenceRefs: scorableRefs,
    };
  }

  // Template 3: scope_applicability
  if (SCOPE_APPLICABILITY_RE.test(statement) && !unsupportedOrder &&
      entry.scopeQualifier && entry.valueText &&
      statement.includes(entry.scopeQualifier.normalize('NFKC').replace(/\s/g, '')) &&
      statement.includes(entry.valueText.normalize('NFKC').replace(/\s/g, ''))) {
    const scopeLabel = entry.scopeQualifier;
    const valueLabel = entry.valueText;
    const altScopeLabel = entry.scopeQualifier.includes('秒杀')
      ? '全量常规订单'
      : entry.scopeQualifier.includes('普通')
        ? '仅本次秒杀订单'
        : '所有未限定历史场景';
    const altValueLabel = valueLabel.includes('15')
      ? '30 分钟'
      : valueLabel.includes('30')
        ? '15 分钟'
        : '无时限限制';

    return {
      id: `${baseId}-scope_applicability`,
      mode: 'scorable',
      scorable: true,
      templateId: 'scope_applicability',
      readonlyReason: null,
      title: '适用范围与参数核对',
      question: `针对「${entry.subjectKey}」，哪一项准确反映了当前会议依据的适用范围与结论？`,
      options: [
        `适用于「${altScopeLabel}」，执行「${valueLabel}」`,
        `适用于「${scopeLabel}」，执行「${altValueLabel}」`,
        `适用于「${scopeLabel}」，执行「${valueLabel}」`,
      ],
      correctIndex: 2,
      sameSourceExplanation: `依据原句（${studyUtterance.meetingTitle} · ${studyUtterance.speakerName}）：「${studyUtterance.text}」。当前有效范围仅限「${scopeLabel}」（${valueLabel}），不可外推至其他对象。`,
      gapExplanation: null,
      evidenceRefs: scorableRefs,
    };
  }

  return makeReadonlyCard({
    id: `${baseId}-unsupported`,
    reason: 'unsupported_template',
    title: '未命中受限复习模板（只读不判分）',
    gapExplanation:
      '该条依据虽属当前有效结论，但不在本机 3 套受限练习模板（支付回调/库存锁定/适用范围）内，仅供只读核对。',
    evidenceRefs: scorableRefs,
  });
}

/**
 * Evaluates a user's ephemeral choice strictly against the card's same-source evidence.
 * Does NOT track or accumulate historical scores.
 */
export function evaluateQuizAnswer(card: QuizCard, selectedIndex: number): QuizFeedback {
  if (card.mode !== 'scorable' || !card.scorable || card.correctIndex === null) {
    return {
      scored: false,
      isCorrect: null,
      heading: '当前条目仅供只读核对，不进行对错判分',
      explanation: card.gapExplanation ?? '',
      evidenceRefs: card.evidenceRefs,
    };
  }
  const isCorrect = selectedIndex === card.correctIndex;
  return {
    scored: true,
    isCorrect,
    heading: isCorrect ? '回答与会议依据一致' : '再看看会议依据',
    explanation: card.sameSourceExplanation,
    evidenceRefs: card.evidenceRefs,
  };
}
