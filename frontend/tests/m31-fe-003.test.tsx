/**
 * Wave 31 Batch III tests for `M31-FE-003` (W31-06-01 .. W31-06-04).
 *
 * Verifies:
 * - Three-column parallel presentation (规则依据 / 看到了什么 / 还要验证什么) across
 *   `timeout_constant`, `payment_status_query`, and `inventory_release` with bounded snippets
 *   (displayName + 1-based lineNumber + <=7 lines + <=1,200 UTF-16 chars, zero absolute paths).
 * - Full no-code business checklist when `agentMaterial` is absent, declined, or revoked,
 *   without prompting for repository root path.
 * - Strict downgrade for comment/string matches (`inCommentOrString: true`), unrelated objects,
 *   and same-name unrelated files (`未确认与目标对象关联` / `未定位实现证据`), never retaining
 *   prior line numbers or snippets as evidence.
 * - Immediate clearing of snippets, line numbers, and file names on revoke or `stale` status,
 *   fixed disclaimer `代码行存在不证明已在生产被调用`, zero forbidden claims, and zero Node/FS
 *   imports or persistence/network side effects in `impact.ts` / `Impact.tsx`.
 */

import fs from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import type { DocInput, MeetingUtteranceInput } from '../src/review/agent/clauses';
import { buildBenchmarkTestCases } from '../src/review/agent/testCases';
import {
  clearCodeEvidenceFromAssessment,
  containsForbiddenImpactClaim,
  detectUnrelatedObjectOrSameNameFile,
  evaluateImpactAssessment,
  IMPACT_CATEGORIES,
  IMPACT_MAX_SNIPPET_CHARS,
  IMPACT_MAX_WINDOW_LINES,
  IMPACT_NON_PROOF_DISCLAIMER,
  isAgentMaterialBridgeAvailable,
  resolveMaterialStatusFromBridge,
  type ImpactAssessmentResult,
} from '../src/review/agent/impact';
import { Impact } from '../src/agent/Impact';
import type { AgentMaterialMatchedFile } from '../src/types/bridge';

const FIXTURE_DIR = path.resolve(__dirname, '../../e2e/fixtures/w29');
const IMPACT_TS_PATH = path.resolve(__dirname, '../src/review/agent/impact.ts');
const IMPACT_TSX_PATH = path.resolve(__dirname, '../src/agent/Impact.tsx');

// Escaped forbidden phrases & root-prompt checks so test source avoids bare claims too.
const FORBIDDEN_CLAIM_RE =
  /\u8c03\u7528\u94fe\u5df2\u6838\u5b9e|\u5df2\u4e0a\u7ebf|\u771f\u5b9e\u8c03\u7528\u94fe\u5df2\u6838\u5b9e|\u5df2\u5728\u751f\u4ea7\u8c03\u7528/;
const FORBIDDEN_ROOT_PROMPT_RE = /\u4ed3\u5e93\u6839\u76ee\u5f55/;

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

function buildSyntheticMatchedFiles(): AgentMaterialMatchedFile[] {
  return [
    {
      materialRef: 'ref_order_close_ts_01',
      displayName: 'orderClose.ts',
      matches: [
        {
          category: 'timeout_constant',
          lineNumber: 14,
          startLine: 11,
          endLine: 17,
          snippet: [
            '// 秒杀与普通订单超时配置',
            'export const NORMAL_ORDER_TIMEOUT_MINUTES = 30;',
            'export const SECKILL_ORDER_TIMEOUT_MINUTES = 15;',
            'export function isOrderExpired(orderType: string, elapsedMin: number) {',
            '  const limit = orderType === "seckill" ? SECKILL_ORDER_TIMEOUT_MINUTES : NORMAL_ORDER_TIMEOUT_MINUTES;',
            '  return elapsedMin >= limit;',
            '}',
          ].join('\n'),
          inCommentOrString: false,
        },
      ],
    },
    {
      materialRef: 'ref_payment_gate_py_02',
      displayName: 'paymentGate.py',
      matches: [
        {
          category: 'payment_status_query',
          lineNumber: 25,
          startLine: 23,
          endLine: 28,
          snippet: [
            'def close_unpaid_seckill_order(order_id: str) -> str:',
            '    payment_state = query_payment_status(order_id)',
            '    if payment_state == "paid":',
            '        return "keep_order"',
            '    if payment_state == "payment_unknown":',
            '        return "pending_retry"',
          ].join('\n'),
          inCommentOrString: false,
        },
      ],
    },
    {
      materialRef: 'ref_stock_releaser_java_03',
      displayName: 'StockReleaser.java',
      matches: [
        {
          category: 'inventory_release',
          lineNumber: 38,
          startLine: 36,
          endLine: 41,
          snippet: [
            'public void closeAndReleaseOrderStock(String orderId, boolean closedOk) {',
            '  if (!closedOk) {',
            '    return;',
            '  }',
            '  releaseInventory(orderId);',
            '}',
          ].join('\n'),
          inCommentOrString: false,
        },
      ],
    },
  ];
}

function buildSuiteForV4() {
  const { mat, rows } = loadW29Fixture();
  return buildBenchmarkTestCases({
    oldDoc: mat.documents.v1,
    meetingUtterances: rows,
    newDoc: mat.documents.v4,
    draftVersion: 'v4',
  });
}

function assertCleanAssessment(result: ImpactAssessmentResult, renderedText?: string) {
  expect(result.disclaimer).toBe(IMPACT_NON_PROOF_DISCLAIMER);
  const serialized = JSON.stringify(result);
  expect(FORBIDDEN_CLAIM_RE.test(serialized)).toBe(false);
  expect(FORBIDDEN_ROOT_PROMPT_RE.test(serialized)).toBe(false);
  expect(containsForbiddenImpactClaim(serialized)).toBe(false);
  if (renderedText !== undefined) {
    expect(renderedText).toContain(IMPACT_NON_PROOF_DISCLAIMER);
    expect(FORBIDDEN_CLAIM_RE.test(renderedText)).toBe(false);
    expect(FORBIDDEN_ROOT_PROMPT_RE.test(renderedText)).toBe(false);
  }
}

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
});

afterEach(() => {
  cleanup();
  delete window.copilotBridge;
  vi.restoreAllMocks();
});

describe('M31-FE-003 (W31-06-01..04) R&D Impact Assessment & Non-Proof Presentation', () => {
  it('W31-06-01: renders 3 synthetic impact categories side-by-side with ruleBasis, bounded located evidence, and toVerify', () => {
    const suite = buildSuiteForV4();
    const matchedFiles = buildSyntheticMatchedFiles();
    const onJump = vi.fn();

    const assessment = evaluateImpactAssessment({
      evidenceContext: suite.evidenceContext,
      cases: suite.cases,
      draftVersion: 'v4',
      snapshotKey: 'snap_w31_v4_001',
      materialStatus: 'authorized',
      matchedFiles,
    });

    expect(assessment.items.map((item) => item.category)).toEqual([...IMPACT_CATEGORIES]);
    expect(assessment.summary.locatedCount).toBe(3);
    expect(assessment.hasCodeEvidence).toBe(true);
    expect(assessment.authorizedDisplayNames).toEqual([
      'orderClose.ts',
      'paymentGate.py',
      'StockReleaser.java',
    ]);

    const { container } = render(
      <Impact
        assessment={assessment}
        materialStatus="authorized"
        onJumpToRelatedCase={onJump}
      />,
    );

    expect(screen.getByTestId('w31-impact-disclaimer')).toHaveTextContent(
      IMPACT_NON_PROOF_DISCLAIMER,
    );

    // 1. timeout_constant (default selected)
    expect(screen.getByTestId('w31-impact-col-rule-basis')).toHaveTextContent('规则依据');
    expect(screen.getByTestId('w31-impact-col-rule-basis')).toHaveTextContent('15 分钟');
    expect(screen.getByTestId('w31-impact-col-observed')).toHaveTextContent('看到了什么');
    expect(screen.getByTestId('w31-impact-match-filename-0')).toHaveTextContent('orderClose.ts');
    expect(screen.getByTestId('w31-impact-match-line-0')).toHaveTextContent('第 14 行');
    expect(screen.getByTestId('w31-impact-match-snippet-0')).toHaveTextContent(
      'SECKILL_ORDER_TIMEOUT_MINUTES = 15',
    );
    expect(screen.getByTestId('w31-impact-col-to-verify')).toHaveTextContent('生产调用入口');
    expect(screen.getByTestId('w31-impact-col-to-verify')).toHaveTextContent('异步回调事务一致性');
    expect(screen.getByTestId('w31-impact-col-to-verify')).toHaveTextContent('特性开关与灰度配置');

    // Jump to related acceptance case works cleanly
    fireEvent.click(screen.getByTestId('w31-impact-jump-case-case-normal-18m-unpaid'));
    expect(onJump).toHaveBeenCalledWith('case-normal-18m-unpaid');

    // 2. payment_status_query
    fireEvent.click(screen.getByTestId('w31-impact-tab-payment_status_query'));
    expect(screen.getByTestId('w31-impact-match-filename-0')).toHaveTextContent('paymentGate.py');
    expect(screen.getByTestId('w31-impact-match-line-0')).toHaveTextContent('第 25 行');
    expect(screen.getByTestId('w31-impact-match-snippet-0')).toHaveTextContent(
      'query_payment_status(order_id)',
    );
    expect(screen.getByTestId('w31-impact-col-rule-basis')).toHaveTextContent('先查询支付结果');

    // 3. inventory_release
    fireEvent.click(screen.getByTestId('w31-impact-tab-inventory_release'));
    expect(screen.getByTestId('w31-impact-match-filename-0')).toHaveTextContent(
      'StockReleaser.java',
    );
    expect(screen.getByTestId('w31-impact-match-line-0')).toHaveTextContent('第 38 行');
    expect(screen.getByTestId('w31-impact-match-snippet-0')).toHaveTextContent(
      'releaseInventory(orderId)',
    );
    expect(screen.getByTestId('w31-impact-col-rule-basis')).toHaveTextContent('释放库存');

    assertCleanAssessment(assessment, container.textContent ?? '');
  });

  it('R07 quotes current excerpts without assuming a benchmark value, scope or version', () => {
    const { mat, rows } = loadW29Fixture();
    const { v1, v3, v4 } = mat.documents;
    function basis(newDoc: DocInput) {
      const suite = buildBenchmarkTestCases({ oldDoc: v1, meetingUtterances: rows, newDoc });
      return evaluateImpactAssessment({
        evidenceContext: suite.evidenceContext, cases: suite.cases, materialStatus: 'unavailable',
      }).items[0].ruleBasis;
    }
    expect(basis(v3).summary).toContain('待核对');
    expect(basis(v3).directRefs.some((r) => r.role === 'new_doc' && r.quote.includes('订单 15 分钟'))).toBe(true);
    v4.chunks[0].content = v4.chunks[0].content.replace('15 分钟', '20 分钟');
    expect(basis(v4).summary).toContain('待核对');
    rows[2].text = rows[2].text.replace('15 分钟', '20 分钟');
    const aligned = basis(v4);
    expect(aligned.summary).toContain('满 20 分钟');
    expect(aligned.summary).not.toContain('15 分钟');
    expect(aligned.directRefs.filter((r) => r.id === v4.chunks[0].chunk_id)).toHaveLength(2);
    for (const item of evaluateImpactAssessment({ materialStatus: 'unavailable' }).items) {
      expect(item.ruleBasis.directRefs).toEqual([]);
      expect(item.ruleBasis.summary).toMatch(/^待核对：.*？$/);
      expect(JSON.stringify(item)).not.toMatch(/15 分钟|30 分钟|15m\/30m/);
    }
  });

  it('W31-06-01: clamps oversized snippets to <=7 lines and <=1200 UTF-16 chars without splitting surrogate pairs or leaking paths', () => {
    const suite = buildSuiteForV4();
    const longFiller = 'a'.repeat(1190) + '\uD83D\uDE80' + 'b'.repeat(50);
    const oversizedMatched: AgentMaterialMatchedFile[] = [
      {
        materialRef: 'ref_oversize_01',
        displayName: 'C:\\Users\\secret\\workspace\\orderClose.ts',
        matches: [
          {
            category: 'timeout_constant',
            lineNumber: 10,
            startLine: 5,
            endLine: 16, // 12 lines (> 7)
            snippet: [
              'line 5',
              'line 6',
              'line 7 orderClose',
              'line 8',
              'line 9',
              `const ORDER_TIMEOUT_MINUTES = 15; // ${longFiller}`,
              'line 11',
              'line 12',
              'line 13',
              'line 14',
              'line 15',
              'line 16',
            ].join('\n'),
            inCommentOrString: false,
          },
        ],
      },
    ];

    const assessment = evaluateImpactAssessment({
      evidenceContext: suite.evidenceContext,
      cases: suite.cases,
      materialStatus: 'authorized',
      matchedFiles: oversizedMatched,
    });

    const timeoutObserved = assessment.items[0]!.observedEvidence;
    expect(timeoutObserved.status).toBe('located');
    if (timeoutObserved.status !== 'located') return;

    const match = timeoutObserved.matches[0]!;
    expect(match.displayName).toBe('orderClose.ts');
    expect(JSON.stringify(assessment)).not.toContain('C:\\Users');
    expect(match.endLine - match.startLine + 1).toBeLessThanOrEqual(IMPACT_MAX_WINDOW_LINES);
    expect(match.snippet.split('\n').length).toBeLessThanOrEqual(IMPACT_MAX_WINDOW_LINES);
    expect(match.snippet.length).toBeLessThanOrEqual(IMPACT_MAX_SNIPPET_CHARS);
    const tailUnit = match.snippet.charCodeAt(match.snippet.length - 1);
    expect(tailUnit >= 0xd800 && tailUnit <= 0xdbff).toBe(false);
  });

  it('W31-06-02: displays complete no-code business checklist without repo-root prompts when bridge is absent, declined, or revoked', () => {
    const suite = buildSuiteForV4();
    const matchedFiles = buildSyntheticMatchedFiles();

    // 1. Missing window.copilotBridge.agentMaterial
    expect(isAgentMaterialBridgeAvailable(window)).toBe(false);
    expect(resolveMaterialStatusFromBridge(false)).toBe('unavailable');

    const unavailableAssessment = evaluateImpactAssessment({
      evidenceContext: suite.evidenceContext,
      cases: suite.cases,
      materialStatus: 'unavailable',
      // Even if stray matchedFiles were passed, unauthorized states MUST ignore them.
      matchedFiles,
    });

    expect(unavailableAssessment.hasCodeEvidence).toBe(false);
    expect(unavailableAssessment.authorizedDisplayNames).toEqual([]);
    expect(unavailableAssessment.summary.noCodeCount).toBe(3);

    const { container, rerender } = render(
      <Impact
        assessment={unavailableAssessment}
        materialStatus="unavailable"
        onRequestMaterialPick={() => {}}
      />,
    );

    expect(screen.getByTestId('w31-impact-disclaimer')).toHaveTextContent(
      IMPACT_NON_PROOF_DISCLAIMER,
    );
    expect(screen.queryByTestId('w31-impact-pick-btn')).toBeNull();
    expect(screen.getByTestId('w31-impact-no-code')).toBeInTheDocument();
    expect(screen.getByTestId('w31-impact-col-to-verify')).toHaveTextContent('生产调用入口');
    expect(screen.getByTestId('w31-impact-col-to-verify')).toHaveTextContent('异步回调事务一致性');
    expect(screen.getByTestId('w31-impact-col-to-verify')).toHaveTextContent('特性开关与灰度配置');
    expect(container.querySelectorAll('input')).toHaveLength(0);
    expect(container.textContent).not.toContain('orderClose.ts');
    expect(container.textContent).not.toContain('第 14 行');
    assertCleanAssessment(unavailableAssessment, container.textContent ?? '');

    // 2. User declined authorization
    const deniedAssessment = evaluateImpactAssessment({
      evidenceContext: suite.evidenceContext,
      cases: suite.cases,
      materialStatus: 'denied',
      matchedFiles,
    });
    expect(deniedAssessment.hasCodeEvidence).toBe(false);
    rerender(<Impact assessment={deniedAssessment} materialStatus="denied" />);
    expect(screen.getByTestId('w31-impact-no-code')).toHaveTextContent('无代码业务检查模式');
    expect(screen.getByTestId('w31-impact-disclaimer')).toHaveTextContent(
      IMPACT_NON_PROOF_DISCLAIMER,
    );
    expect(container.querySelectorAll('input')).toHaveLength(0);
    assertCleanAssessment(deniedAssessment, container.textContent ?? '');

    // 3. User revoked authorization + v3 draft mode surfaces rule gaps cleanly
    const onRebuild = vi.fn();
    const revokedV3Assessment = evaluateImpactAssessment({
      draftVersion: 'v3',
      materialStatus: 'revoked',
      matchedFiles,
    });
    rerender(
      <Impact
        assessment={revokedV3Assessment}
        materialStatus="revoked"
        onRebuildNoCodeChecklist={onRebuild}
      />,
    );
    expect(screen.getByTestId('w31-impact-col-rule-basis')).toHaveTextContent('待核对');
    expect(screen.getByTestId('w31-impact-col-rule-basis')).not.toHaveTextContent('v3 未限定适用订单对象');
    expect(screen.getByTestId('w31-impact-no-code')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('w31-impact-rebuild-btn'));
    expect(onRebuild).toHaveBeenCalledTimes(1);
    assertCleanAssessment(revokedV3Assessment, container.textContent ?? '');
  });

  it('W31-06-03: downgrades comment/string hits, unrelated objects, and same-name unrelated files and clears prior line numbers', () => {
    const suite = buildSuiteForV4();
    const baselineFiles = buildSyntheticMatchedFiles();
    const baseline = evaluateImpactAssessment({
      evidenceContext: suite.evidenceContext,
      cases: suite.cases,
      materialStatus: 'authorized',
      matchedFiles: baselineFiles,
    });
    expect(baseline.summary.locatedCount).toBe(3);

    // Case A: Move matches into comment and string literal (inCommentOrString = true)
    const commentStringFiles: AgentMaterialMatchedFile[] = [
      {
        materialRef: 'ref_order_close_ts_01',
        displayName: 'orderClose.ts',
        matches: [
          {
            category: 'timeout_constant',
            lineNumber: 99,
            startLine: 97,
            endLine: 101,
            snippet: '// ORDER_TIMEOUT_MINUTES = 15 for seckill',
            inCommentOrString: true,
          },
          {
            category: 'payment_status_query',
            lineNumber: 105,
            startLine: 103,
            endLine: 107,
            snippet: 'const hintText = "queryPaymentStatus(orderId)";',
            inCommentOrString: true,
          },
        ],
      },
    ];

    const commentAssessment = evaluateImpactAssessment({
      evidenceContext: suite.evidenceContext,
      cases: suite.cases,
      materialStatus: 'authorized',
      matchedFiles: commentStringFiles,
    });

    expect(commentAssessment.hasCodeEvidence).toBe(false);
    expect(commentAssessment.summary.locatedCount).toBe(0);
    expect(commentAssessment.summary.weakHintCount).toBe(2);

    const tWeak = commentAssessment.items.find((i) => i.category === 'timeout_constant')!;
    const pWeak = commentAssessment.items.find((i) => i.category === 'payment_status_query')!;
    expect(tWeak.observedEvidence.status).toBe('weak_hint');
    expect(tWeak.observedEvidence.isValidCodeEvidence).toBe(false);
    expect(tWeak.observedEvidence.statusLabel).toBe('弱提示（注释/字符串出现词项）');
    expect(pWeak.observedEvidence.status).toBe('weak_hint');
    expect(pWeak.observedEvidence.isValidCodeEvidence).toBe(false);
    // Prior line numbers (14, 25) and new comment line numbers (99, 105) must NOT be retained
    const serializedComment = JSON.stringify(commentAssessment.items.map((i) => i.observedEvidence));
    expect(serializedComment).not.toContain('14');
    expect(serializedComment).not.toContain('99');
    expect(serializedComment).not.toContain('105');
    expect(serializedComment).not.toContain('queryPaymentStatus');

    const { container, rerender } = render(
      <Impact assessment={commentAssessment} materialStatus="authorized" />,
    );
    expect(screen.getByTestId('w31-impact-weak-hint')).toHaveTextContent(
      '弱提示（注释/字符串出现词项）',
    );
    expect(container.textContent).not.toContain('第 14 行');
    expect(container.textContent).not.toContain('第 99 行');

    // Case B: Move matches to unrelated objects (even inside orderClose.ts)
    const unrelatedObjFiles: AgentMaterialMatchedFile[] = [
      {
        materialRef: 'ref_order_close_ts_01',
        displayName: 'orderClose.ts',
        matches: [
          {
            category: 'timeout_constant',
            lineNumber: 42,
            startLine: 40,
            endLine: 44,
            snippet: 'export const COUPON_TIMEOUT_MINUTES = 15;\nexpireCoupon(couponId);',
            inCommentOrString: false,
          },
          {
            category: 'payment_status_query',
            lineNumber: 54,
            startLine: 52,
            endLine: 56,
            snippet: 'const status = await queryPointsBalanceStatus(pointsAccountId);',
            inCommentOrString: false,
          },
          {
            category: 'inventory_release',
            lineNumber: 68,
            startLine: 66,
            endLine: 70,
            snippet: 'await releaseGiftCardStock(giftCardId);',
            inCommentOrString: false,
          },
        ],
      },
    ];

    const unrelatedAssessment = evaluateImpactAssessment({
      evidenceContext: suite.evidenceContext,
      cases: suite.cases,
      materialStatus: 'authorized',
      matchedFiles: unrelatedObjFiles,
    });
    expect(unrelatedAssessment.hasCodeEvidence).toBe(false);
    expect(unrelatedAssessment.summary.locatedCount).toBe(0);
    expect(unrelatedAssessment.summary.unlocatedCount).toBe(3);

    for (const item of unrelatedAssessment.items) {
      expect(item.observedEvidence.status).toBe('unlocated');
      expect(item.observedEvidence.isValidCodeEvidence).toBe(false);
      expect(item.observedEvidence.statusLabel).toBe('未确认与目标对象关联');
    }
    const serializedUnrelated = JSON.stringify(
      unrelatedAssessment.items.map((i) => i.observedEvidence),
    );
    expect(serializedUnrelated).not.toContain('COUPON_TIMEOUT_MINUTES');
    expect(serializedUnrelated).not.toContain('42');
    expect(serializedUnrelated).not.toContain('14');

    rerender(<Impact assessment={unrelatedAssessment} materialStatus="authorized" />);
    expect(screen.getByTestId('w31-impact-unlocated')).toHaveTextContent('未确认与目标对象关联');
    expect(screen.getByTestId('w31-impact-unlocated')).toHaveTextContent('未定位实现证据');
    expect(container.textContent).not.toContain('COUPON_TIMEOUT_MINUTES');
    expect(container.textContent).not.toContain('第 14 行');

    // Case C1: Same-name unrelated file detected via materialRef swap (`expectedMaterialRefByName`)
    const sameNameSwappedFiles: AgentMaterialMatchedFile[] = [
      {
        materialRef: 'ref_swapped_unrelated_999',
        displayName: 'orderClose.ts',
        matches: baselineFiles[0]!.matches,
      },
    ];
    const swappedRefAssessment = evaluateImpactAssessment({
      evidenceContext: suite.evidenceContext,
      cases: suite.cases,
      materialStatus: 'authorized',
      matchedFiles: sameNameSwappedFiles,
      targetObjectScope: {
        expectedMaterialRefByName: { 'orderClose.ts': 'ref_order_close_ts_01' },
      },
    });
    expect(swappedRefAssessment.hasCodeEvidence).toBe(false);
    expect(swappedRefAssessment.items[0]!.observedEvidence.status).toBe('unlocated');
    expect(swappedRefAssessment.items[0]!.observedEvidence.statusLabel).toBe(
      '未确认与目标对象关联',
    );
    expect(JSON.stringify(swappedRefAssessment.items[0]!.observedEvidence)).not.toContain('14');

    // Case C2: Same-name unrelated file detected via unrelated code context (without expectedMaterialRef)
    const sameNameGenericFiles: AgentMaterialMatchedFile[] = [
      {
        materialRef: 'ref_same_name_generic_888',
        displayName: 'orderClose.ts',
        matches: [
          {
            category: 'timeout_constant',
            lineNumber: 7,
            startLine: 5,
            endLine: 9,
            snippet: 'export const SESSION_TIMEOUT_MINUTES = 15;\ncloseSocketConnection(connId);',
            inCommentOrString: false,
          },
        ],
      },
    ];
    const swappedContentAssessment = evaluateImpactAssessment({
      evidenceContext: suite.evidenceContext,
      cases: suite.cases,
      materialStatus: 'authorized',
      matchedFiles: sameNameGenericFiles,
    });
    expect(swappedContentAssessment.hasCodeEvidence).toBe(false);
    expect(swappedContentAssessment.items[0]!.observedEvidence.status).toBe('unlocated');
    expect(swappedContentAssessment.items[0]!.observedEvidence.statusLabel).toBe(
      '未确认与目标对象关联',
    );

    // Case C3: Same-name swapped file with zero regex matches still flags 未确认与目标对象关联
    const emptySwappedAssessment = evaluateImpactAssessment({
      evidenceContext: suite.evidenceContext,
      cases: suite.cases,
      materialStatus: 'authorized',
      matchedFiles: [
        {
          materialRef: 'ref_swapped_empty_000',
          displayName: 'orderClose.ts',
          matches: [],
        },
      ],
      targetObjectScope: {
        expectedMaterialRefByName: { 'orderClose.ts': 'ref_order_close_ts_01' },
      },
    });
    expect(emptySwappedAssessment.hasCodeEvidence).toBe(false);
    expect(emptySwappedAssessment.items[0]!.observedEvidence.statusLabel).toBe(
      '未确认与目标对象关联',
    );

    // Verify `detectUnrelatedObjectOrSameNameFile` does not false-positive on `endpoints` or `export`
    const validCheck = detectUnrelatedObjectOrSameNameFile(
      { materialRef: 'ref_1', displayName: 'orderClose.ts' },
      {
        category: 'timeout_constant',
        lineNumber: 3,
        startLine: 1,
        endLine: 4,
        snippet:
          'export const ORDER_TIMEOUT_MINUTES = 15;\n// endpoints note\ncloseOrder(orderId);',
      },
    );
    expect(validCheck.associated).toBe(true);

    // [M-3] Regression 1: `orderBy` / `orderedItems` / `orderIndex` must NOT falsely match order domain
    for (const falseOrderIdent of [
      'export const timeoutMinutes = 15;\nconst sorted = items.orderBy("createdAt");',
      'export const timeoutMinutes = 15;\nconst count = orderedItems.length;',
      'export const timeoutMinutes = 15;\nconst idx = getOrderIndex(row);',
    ]) {
      const check = detectUnrelatedObjectOrSameNameFile(
        { materialRef: 'ref_order_by', displayName: 'sortHelper.ts' },
        {
          category: 'timeout_constant',
          lineNumber: 1,
          startLine: 1,
          endLine: 2,
          snippet: falseOrderIdent,
        },
      );
      expect(check.associated).toBe(false);
    }

    // [M-3] Regression 2: `bookingId` / `warehouseId` / `parking` (or arbitrary non-order ids)
    // in `payment_status_query` and `inventory_release` without order domain must fail association
    const bookingPaymentCheck = detectUnrelatedObjectOrSameNameFile(
      { materialRef: 'ref_booking', displayName: 'bookingPay.ts' },
      {
        category: 'payment_status_query',
        lineNumber: 2,
        startLine: 1,
        endLine: 3,
        snippet: 'async function checkBooking(bookingId: string) {\n  return queryPaymentStatus(bookingId);\n}',
      },
    );
    expect(bookingPaymentCheck.associated).toBe(false);

    const warehouseStockCheck = detectUnrelatedObjectOrSameNameFile(
      { materialRef: 'ref_warehouse', displayName: 'warehouseReleaser.ts' },
      {
        category: 'inventory_release',
        lineNumber: 2,
        startLine: 1,
        endLine: 3,
        snippet: 'function releaseForSlot(warehouseId: string, parkingSlotId: string) {\n  return releaseInventory(warehouseId);\n}',
      },
    );
    expect(warehouseStockCheck.associated).toBe(false);

    const genericPaymentCheck = detectUnrelatedObjectOrSameNameFile(
      { materialRef: 'ref_generic_pay', displayName: 'genericPay.ts' },
      {
        category: 'payment_status_query',
        lineNumber: 1,
        startLine: 1,
        endLine: 1,
        snippet: 'const status = await queryPaymentStatus(alphaEntityId);',
      },
    );
    expect(genericPaymentCheck.associated).toBe(false);

    // [M-3] Regression 3: "订单" inside a Python docstring or JS/TS string literal next to an unrelated constant must NOT pass
    const pyDocstringCheck = detectUnrelatedObjectOrSameNameFile(
      { materialRef: 'ref_py_doc', displayName: 'misc_job.py' },
      {
        category: 'timeout_constant',
        lineNumber: 3,
        startLine: 1,
        endLine: 4,
        snippet: [
          'def expire_misc(item_id: str):',
          '    """订单超时说明：仅用于展示"""',
          '    timeout_minutes = 15',
          '    return timeout_minutes',
        ].join('\n'),
      },
    );
    expect(pyDocstringCheck.associated).toBe(false);

    const stringLiteralOrderCheck = detectUnrelatedObjectOrSameNameFile(
      { materialRef: 'ref_str_order', displayName: 'miscConfig.ts' },
      {
        category: 'timeout_constant',
        lineNumber: 2,
        startLine: 1,
        endLine: 2,
        snippet: 'const hint = "订单关单秒杀";\nexport const TIMEOUT_MINUTES = 15;',
      },
    );
    expect(stringLiteralOrderCheck.associated).toBe(false);
  });

  it('W31-06-02: preserves exact unavailable vs unrequested vs denied copy when materialStatus prop overrides an existing assessment', () => {
    const suite = buildSuiteForV4();
    const authorized = evaluateImpactAssessment({
      evidenceContext: suite.evidenceContext,
      cases: suite.cases,
      materialStatus: 'authorized',
      matchedFiles: buildSyntheticMatchedFiles(),
    });

    const { rerender } = render(
      <Impact assessment={authorized} materialStatus="unavailable" />,
    );
    expect(screen.getByTestId('w31-impact-no-code')).toHaveTextContent(
      '当前环境未启用本机只读文件代理',
    );
    expect(screen.getByTestId('w31-impact-material-status-badge')).toHaveTextContent(
      '无文件桥 · 纯业务检查模式',
    );

    rerender(<Impact assessment={authorized} materialStatus="unrequested" />);
    expect(screen.getByTestId('w31-impact-no-code')).toHaveTextContent(
      '尚未授权本机参考代码文件',
    );
    expect(screen.getByTestId('w31-impact-material-status-badge')).toHaveTextContent(
      '未选文件 · 纯业务检查模式',
    );

    rerender(<Impact assessment={authorized} materialStatus="denied" />);
    expect(screen.getByTestId('w31-impact-no-code')).toHaveTextContent(
      '未授予本机代码读取权限或已取消选择',
    );
    expect(screen.getByTestId('w31-impact-material-status-badge')).toHaveTextContent(
      '未授权读取 · 纯业务检查模式',
    );
  });

  it('W31-06-01/02: supports controlled selectedCategory, darkMode, optional pick trigger when bridge available, and treats snippet HTML/instructions as inert text', () => {
    const suite = buildSuiteForV4();
    const onSelect = vi.fn();
    const onPick = vi.fn();

    const unrequested = evaluateImpactAssessment({
      evidenceContext: suite.evidenceContext,
      cases: suite.cases,
      materialStatus: 'unrequested',
    });

    const { container, rerender } = render(
      <Impact
        assessment={unrequested}
        materialStatus="unrequested"
        selectedCategory="inventory_release"
        onSelectCategory={onSelect}
        onRequestMaterialPick={onPick}
        darkMode
      />,
    );

    expect(screen.getByTestId('w31-impact-panel')).toHaveAttribute('data-dark-mode', 'true');
    expect(screen.getByTestId('w31-impact-columns')).toHaveAttribute(
      'data-category',
      'inventory_release',
    );
    fireEvent.click(screen.getByTestId('w31-impact-tab-timeout_constant'));
    expect(onSelect).toHaveBeenCalledWith('timeout_constant');
    fireEvent.click(screen.getByTestId('w31-impact-pick-btn'));
    expect(onPick).toHaveBeenCalledTimes(1);

    // Untrusted snippet text containing HTML/script tags renders safely as plain text
    const untrustedAuthorized = evaluateImpactAssessment({
      evidenceContext: suite.evidenceContext,
      cases: suite.cases,
      materialStatus: 'authorized',
      matchedFiles: [
        {
          materialRef: 'ref_untrusted_01',
          displayName: 'orderClose.ts',
          matches: [
            {
              category: 'timeout_constant',
              lineNumber: 2,
              startLine: 1,
              endLine: 3,
              snippet:
                'export const ORDER_TIMEOUT_MINUTES = 15;\nconst payload = "<script>alert(1)</script>";',
              inCommentOrString: false,
            },
          ],
        },
      ],
    });
    rerender(<Impact assessment={untrustedAuthorized} materialStatus="authorized" darkMode />);
    expect(container.querySelectorAll('script')).toHaveLength(0);
    expect(screen.getByTestId('w31-impact-match-snippet-0')).toHaveTextContent(
      '<script>alert(1)</script>',
    );
  });

  it('W31-06-04: immediately zeroes all snippets, line numbers, and file names on revoke click or stale status', () => {
    const suite = buildSuiteForV4();
    const matchedFiles = buildSyntheticMatchedFiles();
    const authorized = evaluateImpactAssessment({
      evidenceContext: suite.evidenceContext,
      cases: suite.cases,
      materialStatus: 'authorized',
      matchedFiles,
    });
    const onRevoke = vi.fn();

    const { container, rerender } = render(
      <Impact
        assessment={authorized}
        materialStatus="authorized"
        onRevokeAuthorization={onRevoke}
      />,
    );

    // Initially shows authorized file and snippet
    expect(screen.getByTestId('w31-impact-authorized-files')).toHaveTextContent('orderClose.ts');
    expect(screen.getByTestId('w31-impact-match-snippet-0')).toHaveTextContent(
      'SECKILL_ORDER_TIMEOUT_MINUTES = 15',
    );

    // Click revoke -> immediately clears snippets, line numbers, and file names
    fireEvent.click(screen.getByTestId('w31-impact-revoke-btn'));
    expect(onRevoke).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId('w31-impact-authorized-files')).toBeNull();
    expect(screen.queryByTestId('w31-impact-match-snippet-0')).toBeNull();
    expect(screen.queryByTestId('w31-impact-match-line-0')).toBeNull();
    expect(screen.getByTestId('w31-impact-no-code')).toBeInTheDocument();
    expect(container.textContent).not.toContain('SECKILL_ORDER_TIMEOUT_MINUTES');
    expect(container.textContent).not.toContain('orderClose.ts');
    expect(container.textContent).not.toContain('第 14 行');
    expect(screen.getByTestId('w31-impact-disclaimer')).toHaveTextContent(
      IMPACT_NON_PROOF_DISCLAIMER,
    );

    // Also verify `stale` materialStatus override immediately clears even if passed old `authorized` object
    rerender(<Impact assessment={authorized} materialStatus="stale" />);
    expect(screen.queryByTestId('w31-impact-authorized-files')).toBeNull();
    expect(screen.queryByTestId('w31-impact-match-snippet-0')).toBeNull();
    expect(screen.queryByTestId('w31-impact-match-line-0')).toBeNull();
    expect(screen.getByTestId('w31-impact-no-code')).toBeInTheDocument();
    expect(container.textContent).not.toContain('SECKILL_ORDER_TIMEOUT_MINUTES');
    expect(container.textContent).not.toContain('orderClose.ts');
    expect(container.textContent).not.toContain('第 14 行');

    // Direct helper clearCodeEvidenceFromAssessment('stale') zeroes all matches across all 3 categories
    const clearedStale = clearCodeEvidenceFromAssessment(authorized, 'stale');
    expect(clearedStale.materialStatus).toBe('stale');
    expect(clearedStale.hasCodeEvidence).toBe(false);
    expect(clearedStale.authorizedDisplayNames).toEqual([]);
    const clearedObsJson = JSON.stringify(clearedStale.items.map((i) => i.observedEvidence));
    expect(clearedObsJson).not.toContain('SECKILL_ORDER_TIMEOUT_MINUTES');
    expect(clearedObsJson).not.toContain('query_payment_status');
    expect(clearedObsJson).not.toContain('releaseInventory');
    expect(clearedObsJson).not.toContain('orderClose.ts');
    expect(clearedObsJson).not.toContain('14');
    expect(clearedObsJson).not.toContain('25');
    expect(clearedObsJson).not.toContain('38');
    // Preserves ruleBasis & toVerify
    expect(clearedStale.items).toHaveLength(3);
    for (const item of clearedStale.items) {
      expect(item.ruleBasis.summary.length).toBeGreaterThan(0);
      expect(item.toVerify).toHaveLength(3);
    }
    assertCleanAssessment(clearedStale, container.textContent ?? '');
  });

  it('W31-06-04: static & runtime scan enforces zero Node/FS/Electron imports, zero forbidden claims, and zero network/storage side effects', () => {
    const impactTsSource = fs.readFileSync(IMPACT_TS_PATH, 'utf-8');
    const impactTsxSource = fs.readFileSync(IMPACT_TSX_PATH, 'utf-8');

    const forbiddenModuleRe =
      /(?:from\s*['"]|import\s*\(\s*['"]|require\s*\(\s*['"])(?:node:)?(?:fs|path|child_process|electron)(?:\/|['"])/;
    const forbiddenElectronPathRe = /(?:from\s*['"]|import\s*\(\s*['"])[^'"]*\/electron(?:\/|['"])/;

    for (const src of [impactTsSource, impactTsxSource]) {
      expect(forbiddenModuleRe.test(src)).toBe(false);
      expect(forbiddenElectronPathRe.test(src)).toBe(false);
      expect(FORBIDDEN_CLAIM_RE.test(src)).toBe(false);
      expect(FORBIDDEN_ROOT_PROMPT_RE.test(src)).toBe(false);
      expect(src).not.toMatch(/\blocalStorage\b|\bsessionStorage\b|\bindexedDB\b/);
      expect(src).not.toMatch(/\bfetch\s*\(|\bXMLHttpRequest\b/);
    }

    const fetchSpy = vi.spyOn(globalThis, 'fetch');
    const suite = buildSuiteForV4();
    const res = evaluateImpactAssessment({
      evidenceContext: suite.evidenceContext,
      cases: suite.cases,
      materialStatus: 'authorized',
      matchedFiles: buildSyntheticMatchedFiles(),
    });
    render(<Impact assessment={res} materialStatus="authorized" />);
    fireEvent.click(screen.getByTestId('w31-impact-tab-payment_status_query'));
    fireEvent.click(screen.getByTestId('w31-impact-tab-inventory_release'));
    fireEvent.click(screen.getByTestId('w31-impact-revoke-btn'));

    expect(fetchSpy).not.toHaveBeenCalled();
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
  });
});
