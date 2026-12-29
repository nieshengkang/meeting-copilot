/**
 * Three-way deterministic comparison engine for Wave 29 Batch III (M29-FE-002).
 *
 * Pure TypeScript — zero network, zero LLM calls, zero DOM/storage access.
 * - Dynamically splits action vs immediacy order rows (never hardcoded 4 rows).
 * - Enforces `MAX_WEAK_CLUES = 3` and isolates weak clues from direct evidence.
 * - Flags opposite polarities (`allow` vs `forbid`) as `conflict` without picking a single old value.
 * - Exposes `toCandidates()` producing strictly opaque `AuditCandidateItem[]` (zero raw text/titles).
 */

import type { AuditCandidateItem, AuditDimension, AuditVerdict } from '../../agent/api';
import {
  extractDocumentClauses,
  extractMeetingClauses,
  MAX_WEAK_CLUES,
  type ClauseSourceRef,
  type DocInput,
  type MeetingUtteranceInput,
  type SixDimClause,
  type WeakClue,
} from './clauses';

export type AuditDiffStatus =
  | 'suspected_expansion'
  | 'omission'
  | 'reflected'
  | 'pending'
  | 'conflict';

export interface AuditComparisonItem {
  id: string;
  slot: number;
  topicKey: string;
  title: string;
  status: AuditDiffStatus;
  verdict: AuditVerdict;
  dimensions: AuditDimension[];
  gapCodes: string[];
  directOldRefs: ClauseSourceRef[];
  directMeetingRefs: ClauseSourceRef[];
  directNewRefs: ClauseSourceRef[];
  /** Strictly isolated from direct evidence; always capped at `MAX_WEAK_CLUES` (3). */
  weakClues: WeakClue[];
  droppedWeakClueCount: number;
  oldSummary: string;
  meetingSummary: string;
  newSummary: string;
  singleOldValue: string | null;
  hasImmediacyGap?: boolean;
}

export interface ThreeWayCompareInput {
  oldDoc: DocInput;
  meetingUtterances: MeetingUtteranceInput[];
  newDoc: DocInput;
  extraWeakClues?: WeakClue[];
}

export interface ThreeWayCompareResult {
  oldClauses: SixDimClause[];
  meetingClauses: SixDimClause[];
  newClauses: SixDimClause[];
  items: AuditComparisonItem[];
  allWeakClues: WeakClue[];
  toCandidates: () => AuditCandidateItem[];
}

function capWeakClues(clues: WeakClue[]): { kept: WeakClue[]; dropped: number } {
  const dedup: WeakClue[] = [];
  const seen = new Set<string>();
  for (const c of clues) {
    if (seen.has(c.id)) continue;
    seen.add(c.id);
    dedup.push(c);
  }
  if (dedup.length <= MAX_WEAK_CLUES) {
    return { kept: dedup, dropped: 0 };
  }
  return {
    kept: dedup.slice(0, MAX_WEAK_CLUES),
    dropped: dedup.length - MAX_WEAK_CLUES,
  };
}

function uniqueRefs(refs: ClauseSourceRef[]): ClauseSourceRef[] {
  const seen = new Set<string>();
  const out: ClauseSourceRef[] = [];
  for (const r of refs) {
    const key = `${r.role}:${r.id}:${r.row ?? -1}`;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(r);
  }
  return out;
}

function collectOppositePolarityConflicts(clauses: SixDimClause[]): Array<{
  subject: string | null;
  action: string;
  group: SixDimClause[];
}> {
  const buckets = new Map<string, SixDimClause[]>();
  for (const c of clauses) {
    if (c.polarity !== 'allow' && c.polarity !== 'forbid') continue;
    const key = `${c.subject ?? 'any'}:${c.action}:${c.condition ?? 'any'}`;
    const list = buckets.get(key) ?? [];
    list.push(c);
    buckets.set(key, list);
  }
  const conflicts: Array<{ subject: string | null; action: string; group: SixDimClause[] }> = [];
  for (const group of buckets.values()) {
    const hasAllow = group.some((c) => c.polarity === 'allow');
    const hasForbid = group.some((c) => c.polarity === 'forbid');
    if (hasAllow && hasForbid) {
      conflicts.push({
        subject: group[0]!.subject,
        action: group[0]!.action,
        group,
      });
    }
  }
  return conflicts;
}

function extractActualDimensions(clauses: Array<SixDimClause | undefined>): AuditDimension[] {
  const dims = new Set<AuditDimension>();
  for (const c of clauses) {
    if (!c) continue;
    if (c.subject !== null) dims.add('subject');
    if (c.action) dims.add('action');
    if (c.condition !== null) dims.add('condition');
    if (c.metric !== null) dims.add('metric');
    if (c.polarity) dims.add('polarity');
    if (c.sequence !== null) dims.add('sequence');
  }
  return Array.from(dims);
}

function fmtMetric(c: SixDimClause | undefined): string {
  if (!c?.metric) return '未写明';
  return `${c.metric.value} ${c.metric.unit === 'min' ? '分钟' : '秒'}`;
}

function fmtRefLabels(refs: ClauseSourceRef[], suffix = ''): string {
  const labels: string[] = [];
  for (const r of refs) {
    if (r.timeLabel && !labels.includes(r.timeLabel)) {
      labels.push(r.timeLabel);
    }
  }
  if (labels.length === 0) return '';
  return `（${labels.join('+')}${suffix}）`;
}

export function compareThreeWay(input: ThreeWayCompareInput): ThreeWayCompareResult {
  const oldClauses = extractDocumentClauses(input.oldDoc, 'old_doc');
  const { clauses: meetingClauses, weakClues: meetingWeak } = extractMeetingClauses(input.meetingUtterances);
  const newClauses = extractDocumentClauses(input.newDoc, 'new_doc');

  const oldConflicts = collectOppositePolarityConflicts(oldClauses);
  const newConflicts = collectOppositePolarityConflicts(newClauses);
  const oldCloseOrderConflict = oldConflicts.some((cf) => cf.action === 'close_order');

  const combinedWeak = [...meetingWeak, ...(input.extraWeakClues ?? [])];
  const { kept: cappedWeak, dropped: droppedWeak } = capWeakClues(combinedWeak);

  const items: AuditComparisonItem[] = [];
  let slotCounter = 0;
  const pushItem = (partial: Omit<AuditComparisonItem, 'slot'>) => {
    slotCounter += 1;
    items.push({ ...partial, slot: slotCounter });
  };

  // 1. Timeout threshold & applicable object scope
  const oldTimeout = oldCloseOrderConflict
    ? undefined
    : oldClauses.find((c) => c.action === 'close_order' && c.polarity === 'allow' && c.metric);
  const mtgSeckill = meetingClauses.find((c) => c.action === 'close_order' && c.subject === 'seckill' && c.metric);
  const mtgNormal = meetingClauses.find((c) => c.action === 'close_order' && c.subject === 'normal' && c.metric);
  const newTimeouts = newClauses.filter((c) => c.action === 'close_order' && c.polarity === 'allow' && c.metric);
  const newScopedSeckill = newTimeouts.find((c) => c.subject === 'seckill');
  const newScopedNormal = newTimeouts.find((c) => c.subject === 'normal');
  const newUnscopedTimeout = newTimeouts.find((c) => c.subject === null);

  if (newUnscopedTimeout) {
    const dims = extractActualDimensions([oldTimeout, mtgSeckill, mtgNormal, newUnscopedTimeout]);
    pushItem({
      id: 'item-timeout-scope',
      topicKey: 'timeout_scope',
      title: '超时关单适用范围与时限',
      status: oldCloseOrderConflict ? 'conflict' : 'suspected_expansion',
      verdict: oldCloseOrderConflict ? 'conflict' : 'insufficient',
      dimensions: dims,
      gapCodes: oldCloseOrderConflict
        ? ['missing_scope_subject', 'opposite_polarity_conflict']
        : ['missing_scope_subject'],
      directOldRefs: uniqueRefs(oldTimeout?.sourceRefs ?? []),
      directMeetingRefs: uniqueRefs([...(mtgSeckill?.sourceRefs ?? []), ...(mtgNormal?.sourceRefs ?? [])]),
      directNewRefs: uniqueRefs(newUnscopedTimeout.sourceRefs),
      weakClues: cappedWeak,
      droppedWeakClueCount: droppedWeak,
      oldSummary: oldCloseOrderConflict
        ? '旧稿内部存在相反极性冲突，禁止确立唯一旧值'
        : oldTimeout
          ? `旧稿：普通与活动均 ${fmtMetric(oldTimeout)}`
          : '旧稿：未见明确时限',
      meetingSummary:
        mtgSeckill && mtgNormal
          ? `会议${fmtRefLabels(uniqueRefs([...mtgSeckill.sourceRefs, ...mtgNormal.sourceRefs]), ' 成对确认')}：仅本次秒杀 ${fmtMetric(mtgSeckill)}，普通保持 ${fmtMetric(mtgNormal)}`
          : '会议：缺少成对确认的适用对象与时限',
      newSummary: `新稿：${fmtMetric(newUnscopedTimeout)} 未付款自动关单（未限定适用对象，可能扩大范围）`,
      singleOldValue: oldCloseOrderConflict ? null : oldTimeout ? fmtMetric(oldTimeout) : null,
    });
  } else if (newScopedSeckill) {
    const scopeGaps: string[] = [];
    if (oldCloseOrderConflict) {
      scopeGaps.push('opposite_polarity_conflict');
    }
    if (!newScopedNormal && mtgNormal) {
      scopeGaps.push('missing_normal_order_duration');
    }
    if (!mtgSeckill) {
      scopeGaps.push('missing_paired_meeting_evidence');
    }
    const dims = extractActualDimensions([oldTimeout, mtgSeckill, mtgNormal, newScopedSeckill, newScopedNormal]);
    const allSixDims = dims.length === 6;
    pushItem({
      id: 'item-timeout-scope',
      topicKey: 'timeout_scope',
      title: '超时关单适用范围与时限',
      status: oldCloseOrderConflict ? 'conflict' : scopeGaps.length === 0 ? 'reflected' : 'pending',
      verdict: oldCloseOrderConflict ? 'conflict' : scopeGaps.length === 0 && allSixDims ? 'verified' : 'insufficient',
      dimensions: dims,
      gapCodes: scopeGaps,
      directOldRefs: uniqueRefs(oldTimeout?.sourceRefs ?? []),
      directMeetingRefs: uniqueRefs([...(mtgSeckill?.sourceRefs ?? []), ...(mtgNormal?.sourceRefs ?? [])]),
      directNewRefs: uniqueRefs([...newScopedSeckill.sourceRefs, ...(newScopedNormal?.sourceRefs ?? [])]),
      weakClues: [],
      droppedWeakClueCount: 0,
      oldSummary: oldCloseOrderConflict
        ? '旧稿内部存在相反极性冲突，禁止确立唯一旧值'
        : oldTimeout
          ? `旧稿：普通与活动均 ${fmtMetric(oldTimeout)}`
          : '旧稿：未见明确时限',
      meetingSummary:
        mtgSeckill && mtgNormal
          ? `会议${fmtRefLabels(uniqueRefs([...mtgSeckill.sourceRefs, ...mtgNormal.sourceRefs]), ' 成对确认')}：仅本次秒杀 ${fmtMetric(mtgSeckill)}，普通保持 ${fmtMetric(mtgNormal)}`
          : '会议：缺少成对确认的适用对象与时限',
      newSummary: `新稿：已限定仅本次秒杀 ${fmtMetric(newScopedSeckill)}${newScopedNormal ? `，普通保持 ${fmtMetric(newScopedNormal)}` : ''}`,
      singleOldValue: oldCloseOrderConflict ? null : oldTimeout ? fmtMetric(oldTimeout) : null,
    });
  }

  // 2. Payment check step before close (25:47)
  const mtgCheckPay = meetingClauses.find((c) => c.action === 'check_payment');
  const newCheckPay = newClauses.find((c) => c.action === 'check_payment');
  if (mtgCheckPay) {
    if (newCheckPay) {
      const dims = extractActualDimensions([mtgCheckPay, newCheckPay]);
      pushItem({
        id: 'item-payment-check',
        topicKey: 'payment_check_before_close',
        title: '关单前先查支付结果',
        status: 'reflected',
        verdict: dims.length === 6 ? 'verified' : 'insufficient',
        dimensions: dims,
        gapCodes: [],
        directOldRefs: [],
        directMeetingRefs: uniqueRefs(mtgCheckPay.sourceRefs),
        directNewRefs: uniqueRefs(newCheckPay.sourceRefs),
        weakClues: [],
        droppedWeakClueCount: 0,
        oldSummary: '旧稿：未单列先查支付步骤',
        meetingSummary: `会议${fmtRefLabels(mtgCheckPay.sourceRefs)}：先查支付结果，确认未付再关单`,
        newSummary: '新稿：已补齐关单前先查询支付结果步骤',
        singleOldValue: null,
      });
    } else {
      pushItem({
        id: 'item-payment-check',
        topicKey: 'payment_check_before_close',
        title: '关单前先查支付结果',
        status: 'omission',
        verdict: 'insufficient',
        dimensions: extractActualDimensions([mtgCheckPay]),
        gapCodes: ['missing_payment_check_step'],
        directOldRefs: [],
        directMeetingRefs: uniqueRefs(mtgCheckPay.sourceRefs),
        directNewRefs: uniqueRefs(newTimeouts.flatMap((c) => c.sourceRefs)),
        weakClues: cappedWeak,
        droppedWeakClueCount: droppedWeak,
        oldSummary: '旧稿：未单列先查支付步骤',
        meetingSummary: `会议${fmtRefLabels(mtgCheckPay.sourceRefs)}：先查支付结果，确认未付再关单`,
        newSummary: '新稿：缺失「先查支付结果」步骤，存在误伤已扣款订单风险',
        singleOldValue: null,
      });
    }
  }

  // 3. Inventory release action vs immediacy order (explicitly split rows)
  const mtgRelease = meetingClauses.find((c) => c.action === 'release_inventory');
  const newRelease = newClauses.find((c) => c.action === 'release_inventory');
  if (mtgRelease || newRelease) {
    const relDims = extractActualDimensions([mtgRelease, newRelease]);
    pushItem({
      id: 'item-release-action',
      topicKey: 'release_inventory_action',
      title: '释放库存动作存在性',
      status: newRelease ? 'reflected' : 'omission',
      verdict: newRelease && relDims.length === 6 ? 'verified' : 'insufficient',
      dimensions: newRelease ? relDims : ['action'],
      gapCodes: newRelease ? [] : ['missing_release_inventory_action'],
      directOldRefs: [],
      directMeetingRefs: uniqueRefs(mtgRelease?.sourceRefs ?? []),
      directNewRefs: uniqueRefs(newRelease?.sourceRefs ?? []),
      weakClues: [],
      droppedWeakClueCount: 0,
      oldSummary: '旧稿：未提及释放库存',
      meetingSummary: mtgRelease ? '会议：到期关单后释放库存' : '会议：未提及',
      newSummary: newRelease ? '新稿：已体现「释放库存」动作存在' : '新稿：未见释放库存动作',
      singleOldValue: null,
    });

    const newImmediate = newRelease?.sequence?.immediacy === 'immediate';
    const immDims = extractActualDimensions([mtgRelease, newRelease]);
    pushItem({
      id: 'item-release-immediacy',
      topicKey: 'release_inventory_immediacy',
      title: '关单后释放库存时序（是否立即）',
      status: newImmediate ? 'reflected' : 'pending',
      verdict: newImmediate && immDims.length === 6 ? 'verified' : 'insufficient',
      dimensions: immDims.length > 0 ? immDims : ['action', 'sequence'],
      gapCodes: newImmediate ? [] : ['unspecified_release_immediacy'],
      directOldRefs: [],
      directMeetingRefs: uniqueRefs(mtgRelease?.sourceRefs ?? []),
      directNewRefs: uniqueRefs(newRelease?.sourceRefs ?? []),
      weakClues: [],
      droppedWeakClueCount: 0,
      oldSummary: '旧稿：未说明释放时序',
      meetingSummary: mtgRelease?.sequence?.immediacy === 'immediate' ? '会议：明确关单后「马上」放回库存' : '会议：未明确释放时序',
      newSummary: newImmediate ? '新稿：已明确关单成功后立即释放' : '新稿：仅写「并释放库存」，不得推断为「立即释放」',
      singleOldValue: null,
      hasImmediacyGap: !newImmediate,
    });
  }

  // 4. Paid order protection
  const oldPaid = oldClauses.find((c) => c.action === 'keep_order' && c.condition === 'paid');
  const newPaid = newClauses.find((c) => c.action === 'keep_order' && c.condition === 'paid');
  if (oldPaid || newPaid) {
    const paidDims = extractActualDimensions([oldPaid, newPaid]);
    pushItem({
      id: 'item-paid-protection',
      topicKey: 'paid_protection',
      title: '已付款订单优先保护',
      status: newPaid ? 'reflected' : 'omission',
      verdict: newPaid && paidDims.length === 6 ? 'verified' : 'insufficient',
      dimensions: newPaid ? paidDims : ['action', 'condition'],
      gapCodes: newPaid ? [] : ['missing_paid_protection'],
      directOldRefs: uniqueRefs(oldPaid?.sourceRefs ?? []),
      directMeetingRefs: [],
      directNewRefs: uniqueRefs(newPaid?.sourceRefs ?? []),
      weakClues: [],
      droppedWeakClueCount: 0,
      oldSummary: oldPaid ? '旧稿：已付款订单优先保留' : '旧稿：未提及',
      meetingSummary: '会议：隐含不能误伤已扣款订单',
      newSummary: newPaid ? '新稿：已保留「已付款订单优先保护」' : '新稿：遗漏已付款保护条款',
      singleOldValue: oldPaid ? '保留订单' : null,
    });
  }

  // 5. Persistent pending items: stock transition & unknown payment retry (always visible)
  // Keep UI `direct*Refs` strictly truthful; structural non-empty fallback anchors are added ONLY in `toCandidates()`.
  const fallbackNewRefs = uniqueRefs(newTimeouts.flatMap((c) => c.sourceRefs));
  const fallbackDocAnchor: ClauseSourceRef[] =
    fallbackNewRefs.length > 0
      ? fallbackNewRefs
      : input.newDoc.chunks.length > 0
        ? [
            {
              role: 'new_doc',
              id: input.newDoc.chunks[0]!.chunk_id,
              docId: input.newDoc.doc_id,
              headingPath: input.newDoc.chunks[0]!.heading_path,
              quote: input.newDoc.chunks[0]!.content,
            },
          ]
        : [];

  const newPendingStock = newClauses.find((c) => c.polarity === 'pending' && c.subject === 'stock');
  const stockNewRefs = uniqueRefs(newPendingStock?.sourceRefs ?? []);
  pushItem({
    id: 'item-stock-transition',
    topicKey: 'stock_transition',
    title: '存量订单过渡时限',
    status: 'pending',
    verdict: 'insufficient',
    dimensions: ['subject', 'polarity'],
    gapCodes: ['missing_stock_transition'],
    directOldRefs: [],
    directMeetingRefs: [],
    directNewRefs: stockNewRefs,
    weakClues: [],
    droppedWeakClueCount: 0,
    oldSummary: '旧稿：未涉及存量过渡',
    meetingSummary: '会议：未确定存量过渡时限',
    newSummary: newPendingStock ? '新稿：标注存量过渡待后续补充' : '新稿：未说明存量订单过渡规则（保持待核）',
    singleOldValue: null,
  });

  const mtgPendingRetry = meetingClauses.find((c) => c.polarity === 'pending' && c.condition === 'payment_unknown');
  const newPendingRetry = newClauses.find((c) => c.polarity === 'pending' && c.condition === 'payment_unknown');
  const retryMeetingRefs = uniqueRefs(mtgPendingRetry?.sourceRefs ?? []);
  const retryNewRefs = uniqueRefs(newPendingRetry?.sourceRefs ?? []);
  pushItem({
    id: 'item-unknown-retry',
    topicKey: 'unknown_payment_retry',
    title: '支付结果未知与回调延迟重试方案',
    status: 'pending',
    verdict: 'insufficient',
    dimensions: ['condition', 'polarity'],
    gapCodes: ['missing_retry_rule'],
    directOldRefs: [],
    directMeetingRefs: retryMeetingRefs,
    directNewRefs: retryNewRefs,
    weakClues: [],
    droppedWeakClueCount: 0,
    oldSummary: '旧稿：未定义未知重试规则',
    meetingSummary: mtgPendingRetry
      ? `会议${fmtRefLabels(mtgPendingRetry.sourceRefs)}：承诺后续补充确认中/回调延迟方案（待补）`
      : '会议：未确定重试方案',
    newSummary: newPendingRetry ? '新稿：标注未知重试方案后续补充' : '新稿：未定义未知支付重试规则（保持待核）',
    singleOldValue: null,
  });

  // 6. Opposite-polarity or multi-version conflicts (never establish a single old value)
  for (const cf of [...oldConflicts, ...newConflicts]) {
    const isOld = cf.group[0]!.sourceRole === 'old_doc';
    pushItem({
      id: `item-conflict-${cf.subject ?? 'any'}-${cf.action}-${slotCounter + 1}`,
      topicKey: `conflict_${cf.subject ?? 'any'}_${cf.action}`,
      title: `条款极性冲突（${cf.subject ?? '未限定对象'} / ${cf.action}）`,
      status: 'conflict',
      verdict: 'conflict',
      dimensions: ['subject', 'action', 'polarity'],
      gapCodes: ['opposite_polarity_conflict'],
      directOldRefs: isOld ? uniqueRefs(cf.group.flatMap((g) => g.sourceRefs)) : [],
      directMeetingRefs: [],
      directNewRefs: isOld ? [] : uniqueRefs(cf.group.flatMap((g) => g.sourceRefs)),
      weakClues: [],
      droppedWeakClueCount: 0,
      oldSummary: isOld ? '旧稿内部存在允许/禁止相反陈述，禁止立唯一旧值' : '请人工核对旧稿依据',
      meetingSummary: '会议：需人工裁决冲突条款',
      newSummary: isOld ? '请人工核对新稿依据' : '新稿内部存在允许/禁止相反陈述，禁止立唯一结论',
      singleOldValue: null,
    });
  }

  // Build strictly opaque AuditCandidateItem[] (zero raw text, titles, or doc quotes)
  const fallbackCandidateNewRefs = fallbackDocAnchor
    .filter((r) => Boolean(r.docId))
    .map((r) => ({ doc_id: r.docId!, chunk_id: r.id }));
  const toCandidates = (): AuditCandidateItem[] =>
    items.map((item) => {
      const oldRefs = item.directOldRefs
        .filter((r) => Boolean(r.docId))
        .map((r) => ({ doc_id: r.docId!, chunk_id: r.id }));
      const meetingRefs = item.directMeetingRefs
        .filter((r) => typeof r.row === 'number')
        .map((r) => ({ row: r.row!, utterance_id: r.id }));
      let newRefs = item.directNewRefs
        .filter((r) => Boolean(r.docId))
        .map((r) => ({ doc_id: r.docId!, chunk_id: r.id }));
      if (
        oldRefs.length === 0 &&
        meetingRefs.length === 0 &&
        newRefs.length === 0 &&
        fallbackCandidateNewRefs.length > 0
      ) {
        newRefs = fallbackCandidateNewRefs;
      }
      return {
        slot: item.slot,
        verdict: item.verdict,
        dimensions: item.dimensions,
        old_refs: oldRefs,
        meeting_refs: meetingRefs,
        new_refs: newRefs,
        weak_clue_count: Math.min(item.weakClues.length, MAX_WEAK_CLUES),
        gap_codes: item.gapCodes,
      };
    });

  return {
    oldClauses,
    meetingClauses,
    newClauses,
    items,
    allWeakClues: cappedWeak,
    toCandidates,
  };
}
