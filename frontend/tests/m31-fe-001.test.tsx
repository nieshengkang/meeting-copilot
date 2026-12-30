/**
 * Wave 31 Batch II tests for `M31-FE-001` (W31-02-01 .. W31-02-04).
 *
 * Verifies pure-TS four-tuple acceptance test case generation, direct-evidence
 * admissibility (barring `weakClues`/`assumed`), `clauses.ts:141-142` dual callback
 * branches, dynamic sensitivity to premise removal, same-purpose deduplication with
 * `mergedEvidenceRefs`, separate `determinableRate` & `fourTupleCompleteRate`,
 * zero-denominator audit gate failures, zero forbidden execution claims, and zero
 * network/persistence side effects.
 */

import fs from 'node:fs';
import path from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { DocInput, MeetingUtteranceInput } from '../src/review/agent/clauses';
import {
  auditTestCases,
  BENCHMARK_SCENARIO_SPECS,
  buildBenchmarkTestCases,
  buildSingleAcceptanceCase,
  deduplicateTestCases,
  filterTestCases,
  TEST_CASE_CATEGORIES,
  TEST_EXECUTION_STATUS,
  TEST_EXECUTION_STATUS_LABEL,
  type AcceptanceTestCaseInput,
} from '../src/review/agent/testCases';
import {
  assessScenarioEvidence,
  isDirectEvidenceRefValid,
  isEvidenceRefReachable,
  parseObservationConditionViaClauses,
  prepareThreeWayEvidence,
  resolveObservationPaymentState,
  type DirectEvidenceRef,
} from '../src/review/agent/testEvidence';

const FIXTURE_DIR = path.resolve(__dirname, '../../e2e/fixtures/w29');
const SRC_AGENT_DIR = path.resolve(__dirname, '../src/review/agent');
const FORBIDDEN_EXEC_RE = /\u6d4b\u8bd5\u901a\u8fc7|\u5df2\u6267\u884c/;

interface W29Fixture {
  mat: {
    documents: {
      v1: DocInput;
      v3: DocInput;
      v4: DocInput;
    };
  };
  rows: MeetingUtteranceInput[];
}

function loadW29Fixture(): W29Fixture {
  const mat = JSON.parse(fs.readFileSync(path.join(FIXTURE_DIR, 'materials.json'), 'utf-8'));
  const rows = fs
    .readFileSync(path.join(FIXTURE_DIR, 'transcript.jsonl'), 'utf-8')
    .split('\n')
    .filter((ln) => ln.trim().length > 0)
    .map((ln) => JSON.parse(ln) as MeetingUtteranceInput);
  return { mat, rows };
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe('M31-FE-001 four-tuple determinable acceptance cases & evidence admissibility', () => {
  it('W31-02-01 evaluates the 5 benchmark scenarios (v1 + meeting + v4) to 3 determinable / 2 pending_supplement and fixes not_executed', () => {
    const { mat, rows } = loadW29Fixture();
    const suite = buildBenchmarkTestCases({
      oldDoc: mat.documents.v1,
      meetingUtterances: rows,
      newDoc: mat.documents.v4,
    });

    expect(suite.cases).toHaveLength(5);
    expect(suite.metrics.determinableCount).toBe(3);
    expect(suite.metrics.pendingSupplementCount).toBe(2);
    expect(suite.metrics.completeFourTupleDeterminableCount).toBe(3);
    expect(suite.metrics.determinableRate).toBeCloseTo(3 / 5, 6);
    expect(suite.metrics.fourTupleCompleteRate).toBeCloseTo(1, 6);
    expect(suite.metrics.filterTotalsMatch).toBe(true);
    expect(suite.audit.ok).toBe(true);
    expect(suite.audit.status).toBe('gate_ok');

    // Closed categories & executionStatus invariant
    for (const tc of suite.cases) {
      expect(TEST_CASE_CATEGORIES).toContain(tc.category);
      expect(tc.executionStatus).toBe(TEST_EXECUTION_STATUS);
      expect(tc.executionStatusLabel).toBe(TEST_EXECUTION_STATUS_LABEL);
      expect(FORBIDDEN_EXEC_RE.test(JSON.stringify(tc))).toBe(false);
    }

    const byId = new Map(suite.cases.map((c) => [c.id, c]));

    // 1. Normal order at 18m unpaid -> determinable (wait, grounded in 30m evidence)
    const c1 = byId.get('case-normal-18m-unpaid')!;
    expect(c1.category).toBe('positive');
    expect(c1.determinability).toBe('determinable');
    expect(c1.expectedOutcome).toBe('keep_waiting');
    expect(c1.fourTupleComplete).toBe(true);
    expect(c1.expected).toContain('30 分钟');
    expect(c1.directOldRefs.map((r) => r.id)).toContain('chk_v1_01');
    expect(c1.directMeetingRefs.map((r) => r.id)).toEqual(
      expect.arrayContaining(['utt_w29_03', 'utt_w29_04']),
    );
    expect(c1.directNewRefs.map((r) => r.id)).toContain('chk_v4_01');

    // 2. Seckill expired at 15m confirmed unpaid -> determinable (close_order)
    const c2 = byId.get('case-seckill-15m-expired-unpaid')!;
    expect(c2.category).toBe('boundary');
    expect(c2.determinability).toBe('determinable');
    expect(c2.expectedOutcome).toBe('close_order');
    expect(c2.fourTupleComplete).toBe(true);
    expect(c2.expected).toContain('关闭订单');
    expect(c2.directOldRefs.map((r) => r.id)).toContain('chk_v1_01');
    expect(c2.directMeetingRefs.map((r) => r.id)).toEqual(
      expect.arrayContaining(['utt_w29_03', 'utt_w29_04', 'utt_w29_06']),
    );
    expect(c2.directNewRefs.map((r) => r.id)).toContain('chk_v4_01');

    // 3. Callback delayed but payment succeeded -> determinable (keep_order)
    const c3 = byId.get('case-callback-delay-paid-query')!;
    expect(c3.category).toBe('exception');
    expect(c3.determinability).toBe('determinable');
    expect(c3.expectedOutcome).toBe('keep_order');
    expect(c3.fourTupleComplete).toBe(true);
    expect(c3.expected).toContain('保留订单');
    expect(c3.directOldRefs.map((r) => r.id)).toContain('chk_v1_02');
    expect(c3.directMeetingRefs.map((r) => r.id)).toContain('utt_w29_06');
    expect(c3.directNewRefs.map((r) => r.id)).toEqual(
      expect.arrayContaining(['chk_v4_01', 'chk_v4_02']),
    );

    // 4. Processing / payment_unknown -> pending_supplement
    const c4 = byId.get('case-payment-unknown-processing')!;
    expect(c4.category).toBe('pending');
    expect(c4.determinability).toBe('pending_supplement');
    expect(c4.missingConditions.map((m) => m.code)).toContain('missing_retry_rule');
    expect(c4.missingConditions.find((m) => m.code === 'missing_retry_rule')?.requiredItems).toEqual([
      '重试次数',
      '重试间隔',
      '最长等待时间',
    ]);

    // 5. Pre-campaign stock order -> pending_supplement
    const c5 = byId.get('case-stock-order-unpaid-transition')!;
    expect(c5.category).toBe('pending');
    expect(c5.determinability).toBe('pending_supplement');
    expect(c5.missingConditions.map((m) => m.code)).toContain('missing_stock_transition');
    expect(
      c5.missingConditions.find((m) => m.code === 'missing_stock_transition')?.requiredItems,
    ).toEqual(['切换时点', '存量订单沿用规则']);

    // Reachability & strict isolation of weak clues (utt_w29_01, utt_w29_02, utt_w29_05)
    for (const tc of [c1, c2, c3]) {
      expect(tc.precondition.trim().length).toBeGreaterThan(0);
      expect(tc.action.trim().length).toBeGreaterThan(0);
      expect(tc.expected.trim().length).toBeGreaterThan(0);
      expect(tc.evidenceRefs.length).toBeGreaterThanOrEqual(3);
      for (const ref of tc.evidenceRefs) {
        expect(isDirectEvidenceRefValid(ref, suite.evidenceContext.weakClueIds)).toBe(true);
        expect(
          isEvidenceRefReachable(ref, {
            oldDoc: mat.documents.v1,
            meetingUtterances: rows,
            newDoc: mat.documents.v4,
          }),
        ).toBe(true);
        expect(['utt_w29_01', 'utt_w29_02', 'utt_w29_05']).not.toContain(ref.id);
      }
    }

    // Opaque candidate projection contains zero raw text/quotes
    const candidates = suite.toCandidates();
    expect(candidates).toHaveLength(5);
    expect(candidates.map((c) => c.slot)).toEqual([1, 2, 3, 4, 5]);
    const serializedCands = JSON.stringify(candidates);
    expect(serializedCands).not.toContain('普通订单');
    expect(serializedCands).not.toContain('先查询支付');
  });

  it('W31-02-01 covers both clauses.ts:141-142 callback-delay branches (paid/determinable vs payment_unknown/pending_supplement)', () => {
    const { mat, rows } = loadW29Fixture();
    const ctx = prepareThreeWayEvidence({
      oldDoc: mat.documents.v1,
      meetingUtterances: rows,
      newDoc: mat.documents.v4,
    });

    // Direct clauses.ts:141-142 precedence check
    expect(parseObservationConditionViaClauses('回调延迟，已查到支付成功')).toBe('paid');
    expect(parseObservationConditionViaClauses('仅回调延迟')).toBe('payment_unknown');

    // Resolver safe handling even when negated "无支付成功" appears alongside callback delay
    expect(
      resolveObservationPaymentState({ paymentObservation: '含明确支付成功 + 回调延迟' }),
    ).toBe('paid');
    expect(
      resolveObservationPaymentState({ paymentObservation: '仅回调延迟无支付成功' }),
    ).toBe('payment_unknown');

    // Branch A: callback delay + explicit payment success -> paid / determinable
    const branchPaid = buildSingleAcceptanceCase(ctx, {
      id: 'cb-paid',
      title: '含明确支付成功 + 回调延迟',
      purposeKey: 'callback_delay_paid_keep_order',
      scopeSubject: 'seckill',
      category: 'exception',
      orderType: 'seckill',
      paymentState: 'unpaid_confirmed',
      paymentObservation: '含明确支付成功 + 回调延迟',
      elapsedMinutes: 15,
    });
    expect(branchPaid.trialContext.paymentState).toBe('paid');
    expect(branchPaid.determinability).toBe('determinable');
    expect(branchPaid.expectedOutcome).toBe('keep_order');
    expect(branchPaid.expected).toContain('保留订单');

    // Branch B1: callback delay only (no payment success string) -> payment_unknown / pending_supplement
    const branchDelayOnly = buildSingleAcceptanceCase(ctx, {
      id: 'cb-only',
      title: '仅回调延迟',
      purposeKey: 'callback_delay_unknown_retry',
      scopeSubject: 'seckill',
      category: 'exception',
      orderType: 'seckill',
      paymentState: 'paid',
      paymentObservation: '仅回调延迟',
      elapsedMinutes: 15,
    });
    expect(branchDelayOnly.trialContext.paymentState).toBe('payment_unknown');
    expect(branchDelayOnly.determinability).toBe('pending_supplement');
    expect(branchDelayOnly.missingConditions.map((m) => m.code)).toContain('missing_retry_rule');

    // Branch B2: explicit negated phrasing "仅回调延迟无支付成功" -> payment_unknown / pending_supplement
    const branchDelayNegated = buildSingleAcceptanceCase(ctx, {
      id: 'cb-negated',
      title: '仅回调延迟无支付成功',
      purposeKey: 'callback_delay_unknown_retry_negated',
      scopeSubject: 'seckill',
      category: 'exception',
      orderType: 'seckill',
      paymentState: 'paid',
      paymentObservation: '仅回调延迟无支付成功',
      elapsedMinutes: 15,
    });
    expect(branchDelayNegated.trialContext.paymentState).toBe('payment_unknown');
    expect(branchDelayNegated.determinability).toBe('pending_supplement');
    expect(branchDelayNegated.missingConditions.map((m) => m.code)).toContain('missing_retry_rule');
  });

  it('W31-02-02 dynamically updates counts when removing 25:14, removing 25:47, or switching to v3, and deduplicates with mergedEvidenceRefs + separated dual rates', () => {
    const { mat, rows } = loadW29Fixture();

    // 1. Delete 25:14 (utt_w29_04) -> 24:58 becomes unpaired weak clue -> cases #1 & #2 drop to pending_supplement
    const without2514 = buildBenchmarkTestCases({
      oldDoc: mat.documents.v1,
      meetingUtterances: rows.filter((r) => r.utterance_id !== 'utt_w29_04'),
      newDoc: mat.documents.v4,
    });
    expect(without2514.metrics.determinableCount).toBe(1);
    expect(without2514.metrics.pendingSupplementCount).toBe(4);
    expect(
      without2514.cases
        .find((c) => c.id === 'case-normal-18m-unpaid')
        ?.missingConditions.map((m) => m.code),
    ).toContain('missing_paired_meeting_evidence');
    expect(
      without2514.cases
        .find((c) => c.id === 'case-seckill-15m-expired-unpaid')
        ?.missingConditions.map((m) => m.code),
    ).toContain('missing_paired_meeting_evidence');

    // 2. Delete 25:47 (utt_w29_06) -> cases #2 & #3 lose check_payment -> drop to pending_supplement
    const without2547 = buildBenchmarkTestCases({
      oldDoc: mat.documents.v1,
      meetingUtterances: rows.filter((r) => r.utterance_id !== 'utt_w29_06'),
      newDoc: mat.documents.v4,
    });
    expect(without2547.metrics.determinableCount).toBe(1);
    expect(without2547.metrics.pendingSupplementCount).toBe(4);
    expect(
      without2547.cases
        .find((c) => c.id === 'case-seckill-15m-expired-unpaid')
        ?.missingConditions.map((m) => m.code),
    ).toContain('missing_payment_check_step');
    expect(
      without2547.cases
        .find((c) => c.id === 'case-callback-delay-paid-query')
        ?.missingConditions.map((m) => m.code),
    ).toContain('missing_payment_check_step');

    // 3. Switch newDoc to v3 -> missing_scope_subject & missing_payment_check_step -> determinable drops to 0 & audit fails
    const withV3 = buildBenchmarkTestCases({
      oldDoc: mat.documents.v1,
      meetingUtterances: rows,
      newDoc: mat.documents.v3,
    });
    expect(withV3.metrics.determinableCount).toBe(0);
    expect(withV3.metrics.pendingSupplementCount).toBe(5);
    expect(withV3.metrics.determinableRate).toBe(0);
    expect(withV3.metrics.fourTupleCompleteRate).toBeNull();
    expect(withV3.audit.ok).toBe(false);
    expect(withV3.audit.reasons).toContain('zero_determinable_denominator');

    // 4. Same-purpose deduplication on normalized (purposeKey, scopeSubject, expectedOutcome) preserving mergedEvidenceRefs
    const refOld: DirectEvidenceRef = {
      role: 'old_doc',
      id: 'chk_v1_01',
      docId: 'doc_w29_v1',
      quote: '普通订单与活动订单自下单创建起满 30 分钟仍确认未付款的，系统关闭订单。',
      sourceKind: 'direct_doc',
      isDirect: true,
    };
    const refMtg: DirectEvidenceRef = {
      role: 'meeting',
      id: 'utt_w29_04',
      row: 3,
      timeLabel: '25:14',
      quote: '对，只在这次秒杀活动里试。',
      sourceKind: 'direct_meeting_paired',
      isDirect: true,
    };
    const refNew: DirectEvidenceRef = {
      role: 'new_doc',
      id: 'chk_v4_01',
      docId: 'doc_w29_v4',
      quote: '普通订单保持 30 分钟。',
      sourceKind: 'direct_doc',
      isDirect: true,
    };

    const dupInputs: AcceptanceTestCaseInput[] = [
      {
        id: 'dup-1',
        title: '普通订单 18m 未付',
        purposeKey: ' Normal_Order_Wait ',
        scopeSubject: 'normal',
        expectedOutcome: 'keep_waiting',
        category: 'positive',
        determinability: 'determinable',
        precondition: '普通订单第 18 分钟确认未付',
        action: '触发超时检查',
        expected: '继续等待',
        evidenceRefs: [refOld],
      },
      {
        id: 'dup-2',
        title: '普通订单 18m 未付（同目的不同大小写与空格）',
        purposeKey: 'normal_order_wait',
        scopeSubject: '  NORMAL ',
        expectedOutcome: 'KEEP_WAITING',
        category: 'positive',
        determinability: 'determinable',
        precondition: '普通订单第 18 分钟确认未付',
        action: '触发超时检查',
        expected: '继续等待',
        evidenceRefs: [refMtg, refNew],
      },
      {
        // Different scopeSubject -> must NOT merge
        id: 'distinct-scope',
        title: '秒杀订单未付',
        purposeKey: 'normal_order_wait',
        scopeSubject: 'seckill',
        expectedOutcome: 'keep_waiting',
        category: 'boundary',
        determinability: 'determinable',
        precondition: '秒杀订单未付',
        action: '触发检查',
        expected: '继续等待',
        evidenceRefs: [refNew],
      },
      {
        // Incomplete determinable case to verify dual rates are reported separately
        id: 'incomplete-det',
        title: '缺预期字段的异常草稿',
        purposeKey: 'incomplete_determinable_probe',
        scopeSubject: 'seckill',
        expectedOutcome: 'close_order',
        category: 'exception',
        determinability: 'determinable',
        precondition: '条件存在',
        action: '动作存在',
        expected: '   ',
        evidenceRefs: [refNew],
      },
      {
        id: 'pending-case',
        title: '存量未定',
        purposeKey: 'stock_pending',
        scopeSubject: 'stock',
        expectedOutcome: 'pending_supplement',
        category: 'pending',
        determinability: 'pending_supplement',
        precondition: '存量订单',
        action: '核查规则',
        expected: '待补充',
        evidenceRefs: [refNew],
        gapCodes: ['missing_stock_transition'],
      },
    ];

    const deduped = deduplicateTestCases(dupInputs);
    expect(deduped.metrics.rawCount).toBe(5);
    expect(deduped.metrics.totalDedupCount).toBe(4);
    expect(deduped.metrics.determinableCount).toBe(3);
    expect(deduped.metrics.completeFourTupleDeterminableCount).toBe(2);

    // Dual rates separated: 3/4 = 0.75 vs 2/3 ≈ 0.6667
    expect(deduped.metrics.determinableRate).toBeCloseTo(3 / 4, 6);
    expect(deduped.metrics.fourTupleCompleteRate).toBeCloseTo(2 / 3, 6);
    expect(deduped.audit.ok).toBe(false);
    expect(deduped.audit.reasons).toContain('incomplete_four_tuple_on_determinable');

    // Merged case retains complete union of refs
    const mergedNormal = deduped.cases.find((c) => c.id === 'dup-1')!;
    expect(mergedNormal.mergedSourceIds).toEqual(['dup-1', 'dup-2']);
    expect(mergedNormal.mergedEvidenceRefs.map((r) => r.id)).toEqual([
      'chk_v1_01',
      'utt_w29_04',
      'chk_v4_01',
    ]);

    // Filter totals strictly match deduplicated total
    const fDet =
      filterTestCases(deduped.cases, { determinability: 'determinable' }).length +
      filterTestCases(deduped.cases, { determinability: 'pending_supplement' }).length;
    const fCat =
      filterTestCases(deduped.cases, { category: 'positive' }).length +
      filterTestCases(deduped.cases, { category: 'boundary' }).length +
      filterTestCases(deduped.cases, { category: 'exception' }).length +
      filterTestCases(deduped.cases, { category: 'pending' }).length;
    expect(fDet).toBe(deduped.metrics.totalDedupCount);
    expect(fCat).toBe(deduped.metrics.totalDedupCount);
  });

  it('W31-02-03 downgrades missing comparator/origin/scope, polarity conflict, weakClues-only, and assumed-only to pending_supplement with structured missingConditions', () => {
    const { mat, rows } = loadW29Fixture();
    const baseCtx = prepareThreeWayEvidence({
      oldDoc: mat.documents.v1,
      meetingUtterances: rows,
      newDoc: mat.documents.v4,
    });

    // 1. Missing comparator (op: null) in document chunk & thresholdRule
    const noComparatorDoc: DocInput = {
      doc_id: 'doc_no_op',
      version: 'v4',
      chunks: [
        {
          chunk_id: 'chk_no_op',
          heading_path: '1/支付超时规则',
          content:
            '仅限本次秒杀活动订单：自下单创建起 15 分钟，须先查询支付结果，确认未付再关闭订单并释放库存。普通订单保持 30 分钟。',
        },
        mat.documents.v4.chunks[1]!,
      ],
    };
    const noOpCtx = prepareThreeWayEvidence({
      oldDoc: mat.documents.v1,
      meetingUtterances: rows,
      newDoc: noComparatorDoc,
    });
    const seckillNoOp = buildSingleAcceptanceCase(noOpCtx, BENCHMARK_SCENARIO_SPECS[1]!);
    expect(seckillNoOp.determinability).toBe('pending_supplement');
    expect(seckillNoOp.missingConditions.map((m) => m.code)).toContain('missing_comparator');
    expect(seckillNoOp.expected).toContain('待补充');

    const ruleNoOp = buildSingleAcceptanceCase(baseCtx, {
      ...BENCHMARK_SCENARIO_SPECS[1]!,
      thresholdRule: {
        field: 'elapsed',
        op: null,
        value: 15,
        unit: 'min',
        origin: 'order_created',
      },
    });
    expect(ruleNoOp.determinability).toBe('pending_supplement');
    expect(ruleNoOp.missingConditions.map((m) => m.code)).toContain('missing_comparator');

    // 2. Missing timer origin (origin: null) in document chunk & thresholdRule
    const noOriginDoc: DocInput = {
      doc_id: 'doc_no_origin',
      version: 'v4',
      chunks: [
        {
          chunk_id: 'chk_no_orig',
          heading_path: '1/支付超时规则',
          content:
            '仅限本次秒杀活动订单：满 15 分钟，须先查询支付结果，确认未付再关闭订单并释放库存。普通订单保持 30 分钟。',
        },
        mat.documents.v4.chunks[1]!,
      ],
    };
    const noOrigCtx = prepareThreeWayEvidence({
      oldDoc: mat.documents.v1,
      meetingUtterances: rows,
      newDoc: noOriginDoc,
    });
    const seckillNoOrig = buildSingleAcceptanceCase(noOrigCtx, BENCHMARK_SCENARIO_SPECS[1]!);
    expect(seckillNoOrig.determinability).toBe('pending_supplement');
    expect(seckillNoOrig.missingConditions.map((m) => m.code)).toContain('missing_timer_origin');

    const ruleNoOrig = buildSingleAcceptanceCase(baseCtx, {
      ...BENCHMARK_SCENARIO_SPECS[0]!,
      thresholdRule: {
        field: 'elapsed',
        op: 'gte',
        value: 30,
        unit: 'min',
        origin: null,
      },
    });
    expect(ruleNoOrig.determinability).toBe('pending_supplement');
    expect(ruleNoOrig.missingConditions.map((m) => m.code)).toContain('missing_timer_origin');

    // 3. Opposite polarity conflict in oldDoc (allow vs forbid)
    const conflictOldDoc: DocInput = {
      doc_id: 'doc_conflict',
      version: 'v1',
      chunks: [
        {
          chunk_id: 'chk_cf_1',
          heading_path: '1',
          content:
            '秒杀订单自下单创建起满 30 分钟确认未付款允许关闭订单。禁止秒杀订单确认未付款关闭订单。',
        },
      ],
    };
    const conflictSuite = buildBenchmarkTestCases({
      oldDoc: conflictOldDoc,
      meetingUtterances: rows,
      newDoc: mat.documents.v4,
    });
    const conflictSeckill = conflictSuite.cases.find(
      (c) => c.id === 'case-seckill-15m-expired-unpaid',
    )!;
    expect(conflictSeckill.determinability).toBe('pending_supplement');
    expect(conflictSeckill.missingConditions.map((m) => m.code)).toContain(
      'opposite_polarity_conflict',
    );

    // 4. Weak clues only (only background utterances 24:20/24:39/25:31 & unpaired 24:58) + custom weakClue injection attempt
    const weakOnlyMeeting = rows.filter((r) =>
      ['utt_w29_01', 'utt_w29_02', 'utt_w29_03', 'utt_w29_05'].includes(r.utterance_id),
    );
    const weakOnlySuite = buildBenchmarkTestCases({
      oldDoc: mat.documents.v1,
      meetingUtterances: weakOnlyMeeting,
      newDoc: mat.documents.v4,
    });
    expect(weakOnlySuite.metrics.determinableCount).toBe(0);
    expect(weakOnlySuite.metrics.pendingSupplementCount).toBe(5);
    for (const tc of weakOnlySuite.cases) {
      expect(tc.determinability).toBe('pending_supplement');
      expect(tc.missingConditions.length).toBeGreaterThan(0);
      expect(tc.expected).toContain('待补充');
    }

    // Explicitly passing weakCluesOnly or assumedOnly OR injecting weakClue ref id into customDirectRefs must never pass
    const injectedAssessment = assessScenarioEvidence(baseCtx, {
      orderType: 'normal',
      paymentState: 'unpaid_confirmed',
      elapsedMinutes: 18,
      weakCluesOnly: true,
      customDirectRefs: [
        {
          role: 'meeting',
          id: 'utt_w29_01',
          row: 0,
          quote: '现在和普通订单一样，都是半小时。',
          sourceKind: 'direct_meeting_statement',
          isDirect: true,
        },
      ],
    });
    expect(injectedAssessment.determinable).toBe(false);
    expect(injectedAssessment.determinability).toBe('pending_supplement');
    expect(injectedAssessment.missingConditions.map((m) => m.code)).toContain('weak_clues_only');
    expect(injectedAssessment.directMeetingRefs.map((r) => r.id)).not.toContain('utt_w29_01');

    const assumedCase = buildSingleAcceptanceCase(baseCtx, {
      ...BENCHMARK_SCENARIO_SPECS[0]!,
      id: 'assumed-probe',
      assumedOnly: true,
    });
    expect(assumedCase.determinability).toBe('pending_supplement');
    expect(assumedCase.missingConditions.map((m) => m.code)).toContain(
      'assumed_hypothesis_forbidden',
    );
  });

  it('W31-02-04 fails audit on empty/all-blank collections and forbidden labels, with zero network or storage calls', () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch');
    const lsSetSpy = vi.spyOn(Storage.prototype, 'setItem');
    const lsGetSpy = vi.spyOn(Storage.prototype, 'getItem');

    // 1. Empty collection -> audit failure
    const emptyAudit = auditTestCases([]);
    expect(emptyAudit.ok).toBe(false);
    expect(emptyAudit.status).toBe('gate_failed');
    expect(emptyAudit.metrics.determinableRate).toBeNull();
    expect(emptyAudit.metrics.fourTupleCompleteRate).toBeNull();
    expect(emptyAudit.reasons).toEqual(
      expect.arrayContaining([
        'empty_case_set',
        'zero_total_denominator',
        'zero_determinable_denominator',
      ]),
    );

    // 2. All-blank placeholder objects -> audit failure
    const allBlankAudit = auditTestCases([
      {
        id: '   ',
        title: '   ',
        purposeKey: '',
        scopeSubject: ' ',
        expectedOutcome: '',
        precondition: '  ',
        action: '',
        expected: '  ',
        evidenceRefs: [],
      },
      {
        title: '',
        precondition: '',
        action: '',
        expected: '',
      },
    ]);
    expect(allBlankAudit.ok).toBe(false);
    expect(allBlankAudit.metrics.totalDedupCount).toBe(0);
    expect(allBlankAudit.reasons).toEqual(
      expect.arrayContaining([
        'all_blank_cases',
        'zero_total_denominator',
        'zero_determinable_denominator',
      ]),
    );

    // 3. Non-blank stubs with all-blank four-tuples -> determinableCount === 0 -> audit failure
    const blankTupleStubsAudit = auditTestCases([
      {
        id: 'stub-1',
        title: '留白用例 1',
        purposeKey: 'stub_1',
        scopeSubject: 'normal',
        category: 'pending',
        determinability: 'pending_supplement',
        precondition: '   ',
        action: '',
        expected: '   ',
        evidenceRefs: [],
      },
    ]);
    expect(blankTupleStubsAudit.ok).toBe(false);
    expect(blankTupleStubsAudit.metrics.totalDedupCount).toBe(1);
    expect(blankTupleStubsAudit.metrics.determinableCount).toBe(0);
    expect(blankTupleStubsAudit.metrics.fourTupleCompleteRate).toBeNull();
    expect(blankTupleStubsAudit.reasons).toContain('zero_determinable_denominator');

    // 4. Forbidden execution status / text rejected
    const forbiddenStatusAudit = auditTestCases([
      {
        id: 'bad-status',
        title: '非法状态用例',
        purposeKey: 'bad_exec',
        scopeSubject: 'normal',
        expectedOutcome: 'keep_waiting',
        category: 'positive',
        determinability: 'determinable',
        executionStatus: 'passed',
        executionStatusLabel: '\u6d4b\u8bd5\u901a\u8fc7',
        precondition: '条件',
        action: '动作',
        expected: '\u5df2\u6267\u884c',
        evidenceRefs: [
          {
            role: 'new_doc',
            id: 'chk_v4_01',
            docId: 'doc_w29_v4',
            quote: '普通订单保持 30 分钟。',
            sourceKind: 'direct_doc',
            isDirect: true,
          },
        ],
      },
    ]);
    expect(forbiddenStatusAudit.ok).toBe(false);
    expect(forbiddenStatusAudit.reasons).toContain('forbidden_execution_status');

    // 5. Pending category marked determinable or non-direct ref rejected
    const contradictionAudit = auditTestCases([
      {
        id: 'contradiction',
        title: '矛盾标记',
        purposeKey: 'bad_pending',
        scopeSubject: 'stock',
        expectedOutcome: 'pending_supplement',
        category: 'pending',
        determinability: 'determinable',
        precondition: '条件',
        action: '动作',
        expected: '预期',
        evidenceRefs: [
          {
            role: 'new_doc',
            id: 'chk_v4_02',
            docId: 'doc_w29_v4',
            quote: '存量订单',
            sourceKind: 'direct_doc',
            isDirect: false as unknown as true,
          },
        ],
      },
    ]);
    expect(contradictionAudit.ok).toBe(false);
    expect(contradictionAudit.reasons).toEqual(
      expect.arrayContaining([
        'pending_category_marked_determinable',
        'non_direct_evidence_in_determinable',
        'incomplete_four_tuple_on_determinable',
      ]),
    );

    // 6. Static check: source files & benchmark output contain zero forbidden execution words
    const testCasesSrc = fs.readFileSync(path.join(SRC_AGENT_DIR, 'testCases.ts'), 'utf-8');
    const testEvidenceSrc = fs.readFileSync(path.join(SRC_AGENT_DIR, 'testEvidence.ts'), 'utf-8');
    expect(FORBIDDEN_EXEC_RE.test(testCasesSrc)).toBe(false);
    expect(FORBIDDEN_EXEC_RE.test(testEvidenceSrc)).toBe(false);

    // 7. Run benchmark & ensure zero network / zero storage calls
    const { mat, rows } = loadW29Fixture();
    const suite = buildBenchmarkTestCases({
      oldDoc: mat.documents.v1,
      meetingUtterances: rows,
      newDoc: mat.documents.v4,
    });
    expect(suite.audit.ok).toBe(true);
    expect(FORBIDDEN_EXEC_RE.test(JSON.stringify(suite.cases))).toBe(false);
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(lsSetSpy).not.toHaveBeenCalled();
    expect(lsGetSpy).not.toHaveBeenCalled();
  });
});
