// @vitest-environment jsdom
/**
 * Wave 31 Batch III tests for `M31-FE-002` (`W31-05-01` .. `W31-05-04`).
 *
 * Covers:
 * - W31-05-01: Determinability & category filtering, strict filter sum === totalDedupCount,
 *   separate `determinableRate` & `fourTupleCompleteRate`, fixed `未执行` badge, four-tuple
 *   drilldown, missingConditions/gapCodes, and audit failure alerts on empty/zero-denominator sets.
 * - W31-05-02: Read-only `TrialJumpHandle` carrying `(snapshotKey, draftVersion, orderType,
 *   paymentState, elapsedMinutes)`, seamless integration with unmodified `<CounterExample />`,
 *   and in-memory deduplicated `AgendaDraftState` transfer.
 * - W31-05-03: Immediate drilldown collapse, handle invalidation, reuse blocking, and
 *   ephemeral draft reset on `v3 -> v4` version switch, `snapshotKey` change, or `sourcesWithdrawn`.
 * - W31-05-04: Zero forbidden execution wording (`/\u6d4b\u8bd5\u901a\u8fc7|\u5df2\u6267\u884c/`)
 *   and zero `localStorage`/`sessionStorage`/`indexedDB`/network calls in both UI & source files.
 */

import fs from 'node:fs';
import path from 'node:path';
import { StrictMode, useState } from 'react';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { DocInput, MeetingUtteranceInput } from '../src/review/agent/clauses';
import {
  buildBenchmarkTestCases,
  deduplicateTestCases,
  TEST_EXECUTION_STATUS_LABEL,
  type TestCaseSuiteResult,
} from '../src/review/agent/testCases';
import { prepareThreeWayEvidence, type DirectEvidenceRef } from '../src/review/agent/testEvidence';
import { Checks } from '../src/agent/Checks';
import { CounterExample } from '../src/agent/CounterExample';
import {
  addCheckCaseToAgendaDraft,
  buildAgendaItemFromCheckCase,
  createEphemeralAgendaDraft,
  createTrialJumpHandle,
  describeTrialLinkInvalidationReason,
  formatEphemeralAgendaDraft,
  invalidateTrialJumpHandle,
  isTrialJumpHandleUsable,
  removeCheckCaseFromAgendaDraft,
  resetEphemeralAgendaDraft,
  shouldInvalidateTrialLinks,
  toCounterExampleInitialProps,
  type TrialJumpHandle,
} from '../src/agent/trialLink';

const FIXTURE_DIR = path.resolve(__dirname, '../../e2e/fixtures/w29');
const CHECKS_SRC_PATH = path.resolve(__dirname, '../src/agent/Checks.tsx');
const TRIAL_LINK_SRC_PATH = path.resolve(__dirname, '../src/agent/trialLink.ts');

// Unicode escapes keep test files free of literal forbidden execution wording.
const FORBIDDEN_EXEC_RE = /\u6d4b\u8bd5\u901a\u8fc7|\u5df2\u6267\u884c/;

interface W29Fixture {
  mat: {
    documents: {
      v1: DocInput;
      v3: DocInput;
      v4: DocInput;
    };
    comparisons: {
      v1_vs_v3: { snapshot_sha256: string };
      v1_vs_v4: { snapshot_sha256: string };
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

function makeSuiteFromRaw(
  rawCases: Parameters<typeof deduplicateTestCases>[0],
  fixture: W29Fixture,
): TestCaseSuiteResult {
  const evidenceContext = prepareThreeWayEvidence({
    oldDoc: fixture.mat.documents.v1,
    meetingUtterances: fixture.rows,
    newDoc: fixture.mat.documents.v4,
  });
  const deduped = deduplicateTestCases(rawCases, {
    weakClueIds: evidenceContext.weakClueIds,
  });
  return {
    cases: deduped.cases,
    metrics: deduped.metrics,
    audit: deduped.audit,
    evidenceContext,
    toCandidates: () => [],
  };
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('M31-FE-002 Checks panel & bidirectional CounterExample trialLink', () => {
  it('W31-05-01: filters by determinability and category, enforces filter sums === totalDedupCount, separates dual rates, and fixes 未执行 badge', () => {
    const fixture = loadW29Fixture();
    const suite = buildBenchmarkTestCases({
      oldDoc: fixture.mat.documents.v1,
      meetingUtterances: fixture.rows,
      newDoc: fixture.mat.documents.v4,
    });
    const snapshotKey = fixture.mat.comparisons.v1_vs_v4.snapshot_sha256;

    render(<Checks suite={suite} snapshotKey={snapshotKey} draftVersion="v4" />);

    // Summary counts & strict sum verification
    expect(screen.getByTestId('checks-total-dedup').textContent).toBe('5');
    expect(screen.getByTestId('checks-count-determinable').textContent).toBe('3');
    expect(screen.getByTestId('checks-count-pending_supplement').textContent).toBe('2');
    expect(screen.getByTestId('checks-sum-determinability').textContent).toContain('5 / 5');
    expect(screen.getByTestId('checks-sum-determinability').textContent).toContain('与去重总数一致');

    expect(screen.getByTestId('checks-count-positive').textContent).toBe('1');
    expect(screen.getByTestId('checks-count-boundary').textContent).toBe('1');
    expect(screen.getByTestId('checks-count-exception').textContent).toBe('1');
    expect(screen.getByTestId('checks-count-pending').textContent).toBe('2');
    expect(screen.getByTestId('checks-sum-category').textContent).toContain('5 / 5');
    expect(screen.getByTestId('checks-sum-category').textContent).toContain('与去重总数一致');

    // Dual rates strictly separated: 3/5 = 60.0% vs 3/3 = 100.0%
    const detRateCard = screen.getByTestId('checks-metric-determinable-rate');
    const tupleRateCard = screen.getByTestId('checks-metric-four-tuple-rate');
    expect(detRateCard.textContent).toContain('可判定率');
    expect(detRateCard.textContent).toContain('60.0%');
    expect(detRateCard.textContent).toContain('3 / 5');
    expect(tupleRateCard.textContent).toContain('可判定四要素齐全率');
    expect(tupleRateCard.textContent).toContain('100.0%');
    expect(tupleRateCard.textContent).toContain('3 / 3');

    // Fixed 未执行 badge on every rendered case
    expect(screen.queryByTestId('checks-audit-fail-alert')).toBeNull();
    for (const tc of suite.cases) {
      expect(screen.getByTestId(`checks-exec-badge-${tc.id}`).textContent).toBe(
        TEST_EXECUTION_STATUS_LABEL,
      );
      expect(screen.getByTestId(`checks-category-badge-${tc.id}`)).toBeTruthy();
      expect(screen.getByTestId(`checks-det-badge-${tc.id}`)).toBeTruthy();
    }

    // Interactive determinability filtering and sum assertion
    fireEvent.click(screen.getByTestId('checks-filter-det-determinable'));
    const detItems = within(screen.getByTestId('checks-case-list')).getAllByRole('listitem');
    expect(detItems).toHaveLength(3);

    fireEvent.click(screen.getByTestId('checks-filter-det-pending_supplement'));
    const pendItems = within(screen.getByTestId('checks-case-list')).getAllByRole('listitem');
    expect(pendItems).toHaveLength(2);
    expect(detItems.length + pendItems.length).toBe(suite.metrics.totalDedupCount);

    // Reset determinability, then check category counts sum === 5
    fireEvent.click(screen.getByTestId('checks-filter-det-all'));

    fireEvent.click(screen.getByTestId('checks-filter-cat-positive'));
    const posCount = within(screen.getByTestId('checks-case-list')).getAllByRole('listitem').length;
    fireEvent.click(screen.getByTestId('checks-filter-cat-boundary'));
    const bndCount = within(screen.getByTestId('checks-case-list')).getAllByRole('listitem').length;
    fireEvent.click(screen.getByTestId('checks-filter-cat-exception'));
    const excCount = within(screen.getByTestId('checks-case-list')).getAllByRole('listitem').length;
    fireEvent.click(screen.getByTestId('checks-filter-cat-pending'));
    const catPendCount = within(screen.getByTestId('checks-case-list')).getAllByRole('listitem').length;
    expect(posCount + bndCount + excCount + catPendCount).toBe(suite.metrics.totalDedupCount);

    // Combined filter that matches empty set -> shows empty filter notice & resets
    fireEvent.click(screen.getByTestId('checks-filter-det-determinable'));
    expect(screen.getByTestId('checks-filtered-empty')).toBeTruthy();
    fireEvent.click(screen.getByTestId('checks-reset-filters'));
    expect(within(screen.getByTestId('checks-case-list')).getAllByRole('listitem')).toHaveLength(5);

    // Expandable four-tuple drilldown for determinable case
    fireEvent.click(screen.getByTestId('checks-toggle-drilldown-case-normal-18m-unpaid'));
    const normalDrilldown = screen.getByTestId('checks-drilldown-case-normal-18m-unpaid');
    expect(
      screen.getByTestId('checks-tuple-precondition-case-normal-18m-unpaid').textContent,
    ).toContain('普通订单');
    expect(screen.getByTestId('checks-tuple-action-case-normal-18m-unpaid').textContent).toContain(
      '18 分钟',
    );
    expect(
      screen.getByTestId('checks-tuple-expected-case-normal-18m-unpaid').textContent,
    ).toContain('30 分钟');
    expect(screen.getByTestId('checks-tuple-refs-case-normal-18m-unpaid').textContent).toContain(
      'chk_v1_01',
    );
    expect(normalDrilldown.textContent).toContain('utt_w29_04');
    expect(normalDrilldown.textContent).toContain('chk_v4_01');

    // Expandable drilldown for pending_supplement case shows missingConditions & gapCodes
    fireEvent.click(screen.getByTestId('checks-toggle-drilldown-case-payment-unknown-processing'));
    const missingBlock = screen.getByTestId('checks-missing-conditions-case-payment-unknown-processing');
    expect(missingBlock.textContent).toContain('missing_retry_rule');
    expect(missingBlock.textContent).toContain('重试次数');
  });

  it('W31-05-01: raises audit fail alert on empty/zero-denominator suite and separates partial four-tuple rate', () => {
    const fixture = loadW29Fixture();

    // Empty case suite -> gate_failed + zero denominators
    const emptySuite = makeSuiteFromRaw([], fixture);
    const { rerender } = render(
      <Checks suite={emptySuite} snapshotKey="snap-empty" draftVersion="v4" />,
    );
    const emptyAlert = screen.getByTestId('checks-audit-fail-alert');
    expect(emptyAlert.textContent).toContain('empty_case_set');
    expect(emptyAlert.textContent).toContain('zero_total_denominator');
    expect(emptyAlert.textContent).toContain('zero_determinable_denominator');
    expect(screen.getByTestId('checks-determinable-rate-value').textContent).toContain('分母为 0');
    expect(screen.getByTestId('checks-four-tuple-rate-value').textContent).toContain('分母为 0');

    // Incomplete four-tuple on one determinable case -> dual rates strictly separated (50.0% vs 0.0%)
    const validRef: DirectEvidenceRef = {
      role: 'new_doc',
      id: 'chk_v4_01',
      docId: 'doc_w29_v4',
      quote: '普通订单保持 30 分钟。',
      sourceKind: 'direct_doc',
      isDirect: true,
    };
    const partialSuite = makeSuiteFromRaw(
      [
        {
          id: 'det-incomplete',
          title: '缺预期的可判定草稿',
          purposeKey: 'incomplete_probe',
          scopeSubject: 'normal',
          expectedOutcome: 'keep_waiting',
          category: 'positive',
          determinability: 'determinable',
          precondition: '条件存在',
          action: '动作存在',
          expected: '   ',
          evidenceRefs: [validRef],
        },
        {
          id: 'pend-1',
          title: '待补样例',
          purposeKey: 'pending_probe',
          scopeSubject: 'stock',
          expectedOutcome: 'pending_supplement',
          category: 'pending',
          determinability: 'pending_supplement',
          precondition: '存量订单',
          action: '评估过渡',
          expected: '待补充',
          evidenceRefs: [validRef],
          gapCodes: ['missing_stock_transition'],
        },
      ],
      fixture,
    );

    rerender(<Checks suite={partialSuite} snapshotKey="snap-partial" draftVersion="v4" />);
    const partialAlert = screen.getByTestId('checks-audit-fail-alert');
    expect(partialAlert.textContent).toContain('incomplete_four_tuple_on_determinable');
    expect(screen.getByTestId('checks-determinable-rate-value').textContent).toBe('50.0%');
    expect(screen.getByTestId('checks-four-tuple-rate-value').textContent).toBe('0.0%');
  });

  it('W31-05-02: creates immutable TrialJumpHandle, bridges directly to unmodified <CounterExample />, and transfers deduped in-memory agenda items', () => {
    const fixture = loadW29Fixture();
    const suite = buildBenchmarkTestCases({
      oldDoc: fixture.mat.documents.v1,
      meetingUtterances: fixture.rows,
      newDoc: fixture.mat.documents.v4,
    });
    const snapshotKey = fixture.mat.comparisons.v1_vs_v4.snapshot_sha256;
    const seckillCase = suite.cases.find((c) => c.id === 'case-seckill-15m-expired-unpaid')!;

    // Unit checks on immutable TrialJumpHandle & ephemeral AgendaDraft helpers
    const handle = createTrialJumpHandle({
      testCase: seckillCase,
      snapshotKey,
      draftVersion: 'v4',
      createdAtSeq: 1,
    });
    expect(Object.isFrozen(handle)).toBe(true);
    expect(handle).toEqual({
      handleId: `trial-${snapshotKey}-v4-case-seckill-15m-expired-unpaid-1`,
      caseId: 'case-seckill-15m-expired-unpaid',
      snapshotKey,
      draftVersion: 'v4',
      orderType: 'seckill',
      paymentState: 'unpaid_confirmed',
      elapsedMinutes: 15,
      active: true,
      invalidatedReason: null,
      createdAtSeq: 1,
    });
    expect(isTrialJumpHandleUsable(handle, { snapshotKey, draftVersion: 'v4' })).toBe(true);

    const ceProps = toCounterExampleInitialProps(handle)!;
    expect(ceProps).toEqual({
      snapshotKey,
      initialDraft: 'v4',
      initialOrderType: 'seckill',
      initialPaymentState: 'unpaid_confirmed',
      initialMinutes: 15,
    });

    const agendaItem = buildAgendaItemFromCheckCase(seckillCase, handle);
    let draftState = createEphemeralAgendaDraft(snapshotKey);
    const add1 = addCheckCaseToAgendaDraft(draftState, seckillCase, handle);
    expect(add1.addResult.added).toBe(true);
    expect(add1.item.key).toBe(agendaItem.key);
    draftState = add1.state;
    const addDup = addCheckCaseToAgendaDraft(draftState, seckillCase, handle);
    expect(addDup.addResult.added).toBe(false);
    expect(addDup.addResult.reason).toBe('duplicate');
    expect(formatEphemeralAgendaDraft(addDup.state)).toContain('秒杀订单');
    draftState = removeCheckCaseFromAgendaDraft(addDup.state, agendaItem.key);
    expect(draftState.items).toHaveLength(0);
    draftState = resetEphemeralAgendaDraft(add1.state, 'snap-reset');
    expect(draftState.snapshotKey).toBe('snap-reset');
    expect(draftState.items).toHaveLength(0);

    // Component integration harness with unmodified <CounterExample />
    const jumpedHandles: TrialJumpHandle[] = [];
    const addedAgendaEvents: Array<{ key: string; handleId: string }> = [];

    function IntegrationHarness() {
      const [activeJump, setActiveJump] = useState<TrialJumpHandle | null>(null);
      const ceInitial = toCounterExampleInitialProps(activeJump);

      return (
        <div>
          <Checks
            suite={suite}
            snapshotKey={snapshotKey}
            draftVersion="v4"
            darkMode
            onJumpToCounterExample={(h) => {
              jumpedHandles.push(h);
              setActiveJump(h);
            }}
            onAddAgendaItem={(item, h) => {
              addedAgendaEvents.push({ key: item.key, handleId: h.handleId });
            }}
          />
          {ceInitial && activeJump && (
            <CounterExample
              key={`${ceInitial.snapshotKey}-${activeJump.handleId}`}
              snapshotKey={ceInitial.snapshotKey}
              initialDraft={ceInitial.initialDraft}
              initialOrderType={ceInitial.initialOrderType}
              initialPaymentState={ceInitial.initialPaymentState}
              initialMinutes={ceInitial.initialMinutes}
              darkMode
            />
          )}
        </div>
      );
    }

    render(<IntegrationHarness />);

    expect(screen.getByTestId('w31-checks-panel').getAttribute('data-dark-mode')).toBe('true');

    // Click jump on seckill 15m unpaid case from list
    fireEvent.click(screen.getByTestId('checks-jump-btn-case-seckill-15m-expired-unpaid'));
    expect(jumpedHandles).toHaveLength(1);
    const h1 = jumpedHandles[0]!;
    expect(h1.snapshotKey).toBe(snapshotKey);
    expect(h1.draftVersion).toBe('v4');
    expect(h1.orderType).toBe('seckill');
    expect(h1.paymentState).toBe('unpaid_confirmed');
    expect(h1.elapsedMinutes).toBe(15);

    // Verify unmodified <CounterExample /> mounted with exact coordinates
    expect(screen.getByTestId('counter-example-panel').getAttribute('data-snapshot-key')).toBe(
      snapshotKey,
    );
    expect(screen.getByTestId('ce-draft-v4').getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByTestId('ce-order-seckill').getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByTestId('ce-payment-unpaid_confirmed').getAttribute('aria-pressed')).toBe(
      'true',
    );
    expect(screen.getByTestId('ce-elapsed-display').textContent).toBe('15 分钟');
    expect(screen.getByTestId('ce-strict-draft-action').textContent).toBe('关闭订单');
    expect(screen.getByTestId('ce-strict-comparison').textContent).toContain('一致');

    // Open drilldown on normal 18m case and jump from inside drilldown
    fireEvent.click(screen.getByTestId('checks-toggle-drilldown-case-normal-18m-unpaid'));
    fireEvent.click(screen.getByTestId('checks-drilldown-jump-btn-case-normal-18m-unpaid'));
    expect(jumpedHandles).toHaveLength(2);
    expect(screen.getByTestId('ce-order-normal').getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByTestId('ce-elapsed-display').textContent).toBe('18 分钟');
    expect(screen.getByTestId('ce-strict-draft-action').textContent).toBe('继续等待');

    // Transfer pending case into ephemeral agenda draft from list + duplicate click dedup check
    fireEvent.click(screen.getByTestId('checks-agenda-btn-case-payment-unknown-processing'));
    expect(screen.getByTestId('checks-agenda-count').textContent).toBe('1');
    expect(addedAgendaEvents).toHaveLength(1);
    expect(screen.getByTestId('checks-agenda-preview').textContent).toContain('支付态未知');

    fireEvent.click(screen.getByTestId('checks-agenda-btn-case-payment-unknown-processing'));
    expect(screen.getByTestId('checks-agenda-count').textContent).toBe('1');
    expect(screen.getByTestId('checks-agenda-dedup-notice').textContent).toContain('自动去重');

    // Add second case from open drilldown, then verify remove & clear in uncontrolled fallback mode
    fireEvent.click(screen.getByTestId('checks-drilldown-agenda-btn-case-normal-18m-unpaid'));
    expect(screen.getByTestId('checks-agenda-count').textContent).toBe('2');
    expect(addedAgendaEvents).toHaveLength(2);

    const removeButtons = screen.getAllByRole('button', { name: '移除' });
    expect(removeButtons).toHaveLength(2);
    fireEvent.click(removeButtons[0]!);
    expect(screen.getByTestId('checks-agenda-count').textContent).toBe('1');
    fireEvent.click(screen.getByTestId('checks-agenda-clear'));
    expect(screen.getByTestId('checks-agenda-count').textContent).toBe('0');
  });

  it('W31-05-02/03: supports null suite empty state, focusedCaseId/focusNonce re-expand, controlled agendaDraft remove/clear, sourceRevision check, and transition-only sourcesWithdrawn under StrictMode', () => {
    const fixture = loadW29Fixture();
    const suite = buildBenchmarkTestCases({
      oldDoc: fixture.mat.documents.v1,
      meetingUtterances: fixture.rows,
      newDoc: fixture.mat.documents.v4,
    });
    const snapshotKey = fixture.mat.comparisons.v1_vs_v4.snapshot_sha256;

    // Unit checks: describeTrialLinkInvalidationReason & sourceRevision handle matching
    expect(
      describeTrialLinkInvalidationReason(
        { snapshotKey, draftVersion: 'v4', sourcesWithdrawn: true },
        { snapshotKey, draftVersion: 'v4', sourcesWithdrawn: true },
      ),
    ).toBeNull();
    expect(
      describeTrialLinkInvalidationReason(
        { snapshotKey, draftVersion: 'v4', sourcesWithdrawn: false },
        { snapshotKey, draftVersion: 'v4', sourcesWithdrawn: true },
      ),
    ).toContain('来源材料已撤回');

    const revHandle = createTrialJumpHandle({
      testCase: suite.cases[0]!,
      snapshotKey,
      draftVersion: 'v4',
      sourceRevision: 'rev-1',
      createdAtSeq: 21,
    });
    expect(revHandle.sourceRevision).toBe('rev-1');
    expect(
      isTrialJumpHandleUsable(revHandle, {
        snapshotKey,
        draftVersion: 'v4',
        sourceRevision: 'rev-1',
      }),
    ).toBe(true);
    expect(
      isTrialJumpHandleUsable(revHandle, {
        snapshotKey,
        draftVersion: 'v4',
        sourceRevision: 'rev-2',
      }),
    ).toBe(false);
    expect(
      isTrialJumpHandleUsable(revHandle, {
        snapshotKey,
        draftVersion: 'v4',
      }),
    ).toBe(false);

    const noRevHandle = createTrialJumpHandle({
      testCase: suite.cases[0]!,
      snapshotKey,
      draftVersion: 'v4',
      createdAtSeq: 22,
    });
    expect(
      isTrialJumpHandleUsable(noRevHandle, {
        snapshotKey,
        draftVersion: 'v4',
        sourceRevision: 'rev-1',
      }),
    ).toBe(false);

    // Initial mount with sourcesWithdrawn=true under StrictMode must NOT spuriously fire onHandleInvalidated
    const onWithdrawnMountInvalidated = vi.fn();
    const withdrawnMount = render(
      <StrictMode>
        <Checks
          suite={suite}
          snapshotKey={snapshotKey}
          draftVersion="v4"
          focusedCaseId="case-seckill-15m-expired-unpaid"
          sourcesWithdrawn
          onHandleInvalidated={onWithdrawnMountInvalidated}
        />
      </StrictMode>,
    );
    expect(screen.queryByTestId('checks-drilldown-case-seckill-15m-expired-unpaid')).toBeNull();
    expect(screen.getByTestId('checks-invalidation-banner').textContent).toContain('来源材料已撤回');
    expect(onWithdrawnMountInvalidated).not.toHaveBeenCalled();

    // Unrelated prop update while remaining sourcesWithdrawn=true still must NOT fire onHandleInvalidated
    withdrawnMount.rerender(
      <StrictMode>
        <Checks
          suite={suite}
          snapshotKey={snapshotKey}
          draftVersion="v4"
          focusedCaseId="case-seckill-15m-expired-unpaid"
          sourcesWithdrawn
          darkMode
          onHandleInvalidated={onWithdrawnMountInvalidated}
        />
      </StrictMode>,
    );
    expect(onWithdrawnMountInvalidated).not.toHaveBeenCalled();
    withdrawnMount.unmount();

    // Controlled agendaDraft + focusNonce + sourceRevision invalidation
    const agendaOutcome = addCheckCaseToAgendaDraft(
      createEphemeralAgendaDraft(snapshotKey),
      suite.cases[1]!,
    );
    const controlledDraft = agendaOutcome.state;
    const onRemoveAgenda = vi.fn();
    const onClearAgenda = vi.fn();
    const onInvalidated = vi.fn();

    const { rerender } = render(
      <Checks
        suite={null}
        snapshotKey={snapshotKey}
        draftVersion="v4"
        sourceRevision="rev-1"
        agendaDraft={controlledDraft}
        onRemoveAgendaItem={onRemoveAgenda}
        onClearAgendaDraft={onClearAgenda}
        onHandleInvalidated={onInvalidated}
      />,
    );
    expect(screen.getByTestId('checks-empty-state')).toBeTruthy();

    // Load suite & verify controlled agendaDraft exposes 移除 / 清空提纲 controls
    rerender(
      <Checks
        suite={suite}
        snapshotKey={snapshotKey}
        draftVersion="v4"
        sourceRevision="rev-1"
        agendaDraft={controlledDraft}
        onRemoveAgendaItem={onRemoveAgenda}
        onClearAgendaDraft={onClearAgenda}
        onHandleInvalidated={onInvalidated}
      />,
    );
    fireEvent.click(screen.getByTestId(`checks-agenda-remove-${agendaOutcome.item.key}`));
    expect(onRemoveAgenda).toHaveBeenCalledWith(agendaOutcome.item.key);
    fireEvent.click(screen.getByTestId('checks-agenda-clear'));
    expect(onClearAgenda).toHaveBeenCalledTimes(1);

    // Apply a narrow filter that hides seckill case, then focus it via focusedCaseId + focusNonce
    fireEvent.click(screen.getByTestId('checks-filter-cat-positive'));
    expect(screen.queryByTestId('checks-case-case-seckill-15m-expired-unpaid')).toBeNull();

    rerender(
      <Checks
        suite={suite}
        snapshotKey={snapshotKey}
        draftVersion="v4"
        sourceRevision="rev-1"
        focusedCaseId="case-seckill-15m-expired-unpaid"
        focusNonce={1}
        agendaDraft={controlledDraft}
        onRemoveAgendaItem={onRemoveAgenda}
        onClearAgendaDraft={onClearAgenda}
        onHandleInvalidated={onInvalidated}
      />,
    );
    expect(screen.getByTestId('checks-drilldown-case-seckill-15m-expired-unpaid')).toBeTruthy();

    // Manually collapse drilldown, then bump focusNonce with SAME focusedCaseId -> re-expands
    fireEvent.click(screen.getByTestId('checks-toggle-drilldown-case-seckill-15m-expired-unpaid'));
    expect(screen.queryByTestId('checks-drilldown-case-seckill-15m-expired-unpaid')).toBeNull();

    rerender(
      <Checks
        suite={suite}
        snapshotKey={snapshotKey}
        draftVersion="v4"
        sourceRevision="rev-1"
        focusedCaseId="case-seckill-15m-expired-unpaid"
        focusNonce={2}
        agendaDraft={controlledDraft}
        onRemoveAgendaItem={onRemoveAgenda}
        onClearAgendaDraft={onClearAgenda}
        onHandleInvalidated={onInvalidated}
      />,
    );
    expect(screen.getByTestId('checks-drilldown-case-seckill-15m-expired-unpaid')).toBeTruthy();

    // Updating sourceRevision immediately closes drilldown and notifies invalidation
    rerender(
      <Checks
        suite={suite}
        snapshotKey={snapshotKey}
        draftVersion="v4"
        sourceRevision="rev-2"
        focusedCaseId="case-seckill-15m-expired-unpaid"
        focusNonce={2}
        agendaDraft={controlledDraft}
        onRemoveAgendaItem={onRemoveAgenda}
        onClearAgendaDraft={onClearAgenda}
        onHandleInvalidated={onInvalidated}
      />,
    );
    expect(screen.queryByTestId('checks-drilldown-case-seckill-15m-expired-unpaid')).toBeNull();
    expect(screen.getByTestId('checks-invalidation-banner').textContent).toContain('来源版本修订已更新');
    expect(onInvalidated).toHaveBeenCalledTimes(1);
  });

  it('W31-05-03: immediately closes open drilldowns, invalidates handles, blocks reuse, and resets ephemeral agenda on v3 -> v4 switch and source withdrawal', () => {
    const fixture = loadW29Fixture();
    const suiteV3 = buildBenchmarkTestCases({
      oldDoc: fixture.mat.documents.v1,
      meetingUtterances: fixture.rows,
      newDoc: fixture.mat.documents.v3,
    });
    const suiteV4 = buildBenchmarkTestCases({
      oldDoc: fixture.mat.documents.v1,
      meetingUtterances: fixture.rows,
      newDoc: fixture.mat.documents.v4,
    });
    const snapV3 = fixture.mat.comparisons.v1_vs_v3.snapshot_sha256;
    const snapV4 = fixture.mat.comparisons.v1_vs_v4.snapshot_sha256;

    // Unit tests for shouldInvalidateTrialLinks & invalidateTrialJumpHandle
    expect(
      shouldInvalidateTrialLinks(
        { snapshotKey: snapV3, draftVersion: 'v3', sourcesWithdrawn: false },
        { snapshotKey: snapV3, draftVersion: 'v3', sourcesWithdrawn: false },
      ),
    ).toBe(false);
    expect(
      shouldInvalidateTrialLinks(
        { snapshotKey: snapV3, draftVersion: 'v3', sourcesWithdrawn: false },
        { snapshotKey: snapV3, draftVersion: 'v4', sourcesWithdrawn: false },
      ),
    ).toBe(true);
    expect(
      shouldInvalidateTrialLinks(
        { snapshotKey: snapV3, draftVersion: 'v3', sourcesWithdrawn: false },
        { snapshotKey: snapV4, draftVersion: 'v3', sourcesWithdrawn: false },
      ),
    ).toBe(true);
    expect(
      shouldInvalidateTrialLinks(
        { snapshotKey: snapV4, draftVersion: 'v4', sourcesWithdrawn: false },
        { snapshotKey: snapV4, draftVersion: 'v4', sourcesWithdrawn: true },
      ),
    ).toBe(true);

    const activeSample = createTrialJumpHandle({
      testCase: suiteV3.cases[0]!,
      snapshotKey: snapV3,
      draftVersion: 'v3',
      createdAtSeq: 10,
    });
    const invalidatedSample = invalidateTrialJumpHandle(activeSample, '版本切换 v3 -> v4');
    expect(activeSample.active).toBe(true);
    expect(invalidatedSample.active).toBe(false);
    expect(invalidatedSample.invalidatedReason).toBe('版本切换 v3 -> v4');
    expect(toCounterExampleInitialProps(invalidatedSample)).toBeNull();
    expect(
      isTrialJumpHandleUsable(activeSample, { snapshotKey: snapV4, draftVersion: 'v4' }),
    ).toBe(false);

    // Component lifecycle: v3 -> v4 switch
    const onJump = vi.fn();
    const onInvalidated = vi.fn();
    const { rerender } = render(
      <Checks
        suite={suiteV3}
        snapshotKey={snapV3}
        draftVersion="v3"
        onJumpToCounterExample={onJump}
        onHandleInvalidated={onInvalidated}
      />,
    );

    // v3 shows zero_determinable_denominator alert
    expect(screen.getByTestId('checks-audit-fail-alert').textContent).toContain(
      'zero_determinable_denominator',
    );

    // Open drilldown, jump to create v3 handle, and add agenda item
    fireEvent.click(screen.getByTestId('checks-toggle-drilldown-case-normal-18m-unpaid'));
    expect(screen.getByTestId('checks-drilldown-case-normal-18m-unpaid')).toBeTruthy();

    fireEvent.click(screen.getByTestId('checks-jump-btn-case-normal-18m-unpaid'));
    expect(onJump).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('checks-trial-link-status').getAttribute('data-handle-active')).toBe(
      'true',
    );

    fireEvent.click(screen.getByTestId('checks-agenda-btn-case-normal-18m-unpaid'));
    expect(screen.getByTestId('checks-agenda-count').textContent).toBe('1');

    // Switch v3 -> v4: drilldown closes IMMEDIATELY, handle invalidated & reuse blocked
    rerender(
      <Checks
        suite={suiteV4}
        snapshotKey={snapV4}
        draftVersion="v4"
        onJumpToCounterExample={onJump}
        onHandleInvalidated={onInvalidated}
      />,
    );

    expect(screen.queryByTestId('checks-drilldown-case-normal-18m-unpaid')).toBeNull();
    expect(screen.getByTestId('checks-invalidation-banner').textContent).toContain('v3 -> v4');
    expect(onInvalidated).toHaveBeenCalledTimes(1);

    const statusCard = screen.getByTestId('checks-trial-link-status');
    expect(statusCard.getAttribute('data-handle-active')).toBe('false');
    expect(screen.getByTestId('checks-trial-handle-status').textContent).toBe('已废止');
    const reuseBtn = screen.getByTestId('checks-reuse-trial-handle') as HTMLButtonElement;
    expect(reuseBtn.disabled).toBe(true);
    fireEvent.click(reuseBtn);
    expect(onJump).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('checks-agenda-count').textContent).toBe('0');

    // Open fresh v4 drilldown & create v4 handle, then trigger sourcesWithdrawn=true
    fireEvent.click(screen.getByTestId('checks-toggle-drilldown-case-seckill-15m-expired-unpaid'));
    expect(screen.getByTestId('checks-drilldown-case-seckill-15m-expired-unpaid')).toBeTruthy();
    fireEvent.click(screen.getByTestId('checks-jump-btn-case-seckill-15m-expired-unpaid'));
    expect(onJump).toHaveBeenCalledTimes(2);
    fireEvent.click(screen.getByTestId('checks-agenda-btn-case-seckill-15m-expired-unpaid'));
    expect(screen.getByTestId('checks-agenda-count').textContent).toBe('1');

    rerender(
      <Checks
        suite={suiteV4}
        snapshotKey={snapV4}
        draftVersion="v4"
        sourcesWithdrawn
        onJumpToCounterExample={onJump}
        onHandleInvalidated={onInvalidated}
      />,
    );

    expect(screen.queryByTestId('checks-drilldown-case-seckill-15m-expired-unpaid')).toBeNull();
    expect(screen.getByTestId('checks-withdrawn-badge')).toBeTruthy();
    expect(screen.getByTestId('checks-invalidation-banner').textContent).toContain('来源材料已撤回');
    expect(screen.getByTestId('checks-trial-link-status').getAttribute('data-handle-active')).toBe(
      'false',
    );
    expect((screen.getByTestId('checks-reuse-trial-handle') as HTMLButtonElement).disabled).toBe(
      true,
    );
    expect(
      (screen.getByTestId('checks-jump-btn-case-seckill-15m-expired-unpaid') as HTMLButtonElement)
        .disabled,
    ).toBe(true);
    expect(
      (screen.getByTestId('checks-agenda-btn-case-seckill-15m-expired-unpaid') as HTMLButtonElement)
        .disabled,
    ).toBe(true);
    expect(
      (
        screen.getByTestId(
          'checks-toggle-drilldown-case-seckill-15m-expired-unpaid',
        ) as HTMLButtonElement
      ).disabled,
    ).toBe(true);
    expect(screen.getByTestId('checks-agenda-count').textContent).toBe('0');
    expect(onInvalidated).toHaveBeenCalledTimes(2);
  });

  it('W31-05-04: emits zero forbidden execution wording and performs zero browser storage or network calls', () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(() => {
      throw new Error('fetch must not be called');
    });
    const wsSpy = vi.spyOn(globalThis, 'WebSocket');
    const lsSetSpy = vi.spyOn(Storage.prototype, 'setItem');
    const lsGetSpy = vi.spyOn(Storage.prototype, 'getItem');
    const lsRemoveSpy = vi.spyOn(Storage.prototype, 'removeItem');

    const fixture = loadW29Fixture();
    const suite = buildBenchmarkTestCases({
      oldDoc: fixture.mat.documents.v1,
      meetingUtterances: fixture.rows,
      newDoc: fixture.mat.documents.v4,
    });
    const snapshotKey = fixture.mat.comparisons.v1_vs_v4.snapshot_sha256;

    const { container, rerender } = render(
      <Checks suite={suite} snapshotKey={snapshotKey} draftVersion="v4" />,
    );

    // Exercise interactive filtering, drilldown, jump, and agenda flows
    fireEvent.click(screen.getByTestId('checks-filter-det-determinable'));
    fireEvent.click(screen.getByTestId('checks-filter-det-all'));
    fireEvent.click(screen.getByTestId('checks-toggle-drilldown-case-normal-18m-unpaid'));
    fireEvent.click(screen.getByTestId('checks-jump-btn-case-normal-18m-unpaid'));
    fireEvent.click(screen.getByTestId('checks-agenda-btn-case-normal-18m-unpaid'));

    expect(FORBIDDEN_EXEC_RE.test(container.textContent ?? '')).toBe(false);
    expect(FORBIDDEN_EXEC_RE.test(container.innerHTML)).toBe(false);

    // Even if a synthetic caller feeds forbidden text inside cases (with valid executionStatus fields),
    // repeated `.test()` under StrictMode must NEVER skip matches due to `/g` lastIndex statefulness.
    const poisonedSuite = makeSuiteFromRaw(
      [
        {
          id: 'poison-1',
          title: '包含非法状态词的用例 \u6d4b\u8bd5\u901a\u8fc7',
          purposeKey: 'poison_1',
          scopeSubject: 'normal',
          expectedOutcome: 'keep_waiting',
          category: 'positive',
          determinability: 'determinable',
          executionStatus: 'passed',
          executionStatusLabel: '\u5df2\u6267\u884c',
          precondition: '前提',
          action: '动作',
          expected: '预期 \u5df2\u6267\u884c',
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
        {
          id: 'poison-2',
          title: '第二条仅在 expected 含禁止词的用例',
          purposeKey: 'poison_2',
          scopeSubject: 'seckill',
          expectedOutcome: 'close_order',
          category: 'boundary',
          determinability: 'determinable',
          precondition: '前提 \u6d4b\u8bd5\u901a\u8fc7',
          action: '动作 \u5df2\u6267\u884c',
          expected: '预期 \u6d4b\u8bd5\u901a\u8fc7',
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
      ],
      fixture,
    );
    // Also isolate a suite where executionStatus/Label are valid and ONLY case text triggers the regex
    const textOnlyPoisonedSuite: TestCaseSuiteResult = {
      ...poisonedSuite,
      cases: [
        {
          ...poisonedSuite.cases[0]!,
          id: 'text-poison-1',
          title: '仅标题命中 \u6d4b\u8bd5\u901a\u8fc7',
          precondition: '条件正常',
          action: '动作正常',
          expected: '预期正常',
        },
        {
          ...poisonedSuite.cases[1]!,
          id: 'text-poison-2',
          title: '仅预期命中',
          precondition: '条件正常',
          action: '动作正常',
          expected: '预期 \u5df2\u6267\u884c',
        },
      ],
      audit: {
        ...poisonedSuite.audit,
        ok: true,
        status: 'gate_ok',
        reasons: [],
      },
    };
    rerender(
      <StrictMode>
        <Checks suite={textOnlyPoisonedSuite} snapshotKey="snap-poison" draftVersion="v4" />
      </StrictMode>,
    );
    expect(screen.getByTestId('checks-audit-fail-alert').textContent).toContain(
      'forbidden_execution_status',
    );
    expect(screen.getByTestId('checks-exec-badge-text-poison-1').textContent).toBe(
      TEST_EXECUTION_STATUS_LABEL,
    );
    expect(screen.getByTestId('checks-exec-badge-text-poison-2').textContent).toBe(
      TEST_EXECUTION_STATUS_LABEL,
    );
    expect(FORBIDDEN_EXEC_RE.test(container.textContent ?? '')).toBe(false);

    // Re-render under StrictMode again (e.g. clicking a filter) to verify repeated `.test()` stays stateless
    fireEvent.click(screen.getByTestId('checks-filter-det-determinable'));
    expect(screen.getByTestId('checks-audit-fail-alert').textContent).toContain(
      'forbidden_execution_status',
    );
    expect(FORBIDDEN_EXEC_RE.test(container.textContent ?? '')).toBe(false);

    // Single-case StrictMode check where ONLY title matches at index 0 (catches `/g` lastIndex leak across double-render)
    const singleTitlePoisonSuite: TestCaseSuiteResult = {
      ...textOnlyPoisonedSuite,
      cases: [
        {
          ...textOnlyPoisonedSuite.cases[0]!,
          id: 'single-title-poison',
          title: '\u6d4b\u8bd5\u901a\u8fc7',
          precondition: '条件正常',
          action: '动作正常',
          expected: '预期正常',
        },
      ],
      metrics: {
        ...textOnlyPoisonedSuite.metrics,
        rawCount: 1,
        totalDedupCount: 1,
        determinableCount: 1,
        pendingSupplementCount: 0,
        completeFourTupleDeterminableCount: 1,
        determinableRate: 1,
        fourTupleCompleteRate: 1,
        byDeterminability: { determinable: 1, pending_supplement: 0 },
        byCategory: { positive: 1, boundary: 0, exception: 0, pending: 0 },
        filterTotalsMatch: true,
      },
    };
    rerender(
      <StrictMode>
        <Checks suite={singleTitlePoisonSuite} snapshotKey="snap-single-poison" draftVersion="v4" />
      </StrictMode>,
    );
    expect(screen.getByTestId('checks-audit-fail-alert').textContent).toContain(
      'forbidden_execution_status',
    );
    expect(FORBIDDEN_EXEC_RE.test(container.textContent ?? '')).toBe(false);

    // Static source verification for Checks.tsx & trialLink.ts
    const checksSrc = fs.readFileSync(CHECKS_SRC_PATH, 'utf-8');
    const trialLinkSrc = fs.readFileSync(TRIAL_LINK_SRC_PATH, 'utf-8');
    for (const src of [checksSrc, trialLinkSrc]) {
      expect(FORBIDDEN_EXEC_RE.test(src)).toBe(false);
      expect(src).not.toMatch(/\blocalStorage\b/);
      expect(src).not.toMatch(/\bsessionStorage\b/);
      expect(src).not.toMatch(/\bindexedDB\b/);
      expect(src).not.toMatch(/\bfetch\s*\(/);
      expect(src).not.toMatch(/\bWebSocket\b/);
      expect(src).not.toMatch(/['"](?:electron|fs|node:fs|child_process|node:child_process)['"]/);
    }

    expect(fetchSpy).not.toHaveBeenCalled();
    expect(wsSpy).not.toHaveBeenCalled();
    expect(lsSetSpy).not.toHaveBeenCalled();
    expect(lsGetSpy).not.toHaveBeenCalled();
    expect(lsRemoveSpy).not.toHaveBeenCalled();
  });
});
