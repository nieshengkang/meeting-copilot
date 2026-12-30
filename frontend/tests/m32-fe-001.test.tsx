/**
 * Wave 32 Batch II tests for `M32-FE-001` (`W32-02-01` .. `W32-02-04`).
 *
 * Verifies:
 * - W32-02-01: Independent minimal 4-section draft generation for `v3` & `v4`, default goal,
 *   `payment_unknown` / `stock` / polarity conflicts isolated to `【待确认事项】`, and opaque
 *   `toHandoffCandidates()` aligned with `HANDOFF_HTTP.md §4`.
 * - W32-02-02: Support sources isolated in `uiSourcesByItemId` (never leaked into `plainText`),
 *   user-edit reconciliation (`本人补充（待确认）` on unverified edits), and 0 false positives
 *   on `task-id`, `disk-usage`, `ask-user`, `risk-level`, `v3`, `v4`, `3/5`,
 *   `doc_sk-20261230_v4_chunk01`, `不直接改代码`, `未执行`, `待确认`, `买家`, `运营人员`, `后端`.
 * - W32-02-03: All 10 sentinel categories blocked/scrubbed (0 leak from dirty upstream), plus
 *   automatic stripping of rules lacking supporting premises.
 * - W32-02-04: Anti-hallucination (zero borrowing from weakClues/assumed/summaries/other versions),
 *   strict rejection of `\x00`, UTF-16 lone surrogates, and `> 16_384` length overflow,
 *   zero network/storage/DOM/Node usage, and read-only preservation of Wave 29-31 upstream.
 */

import fs from 'node:fs';
import path from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { DocInput, MeetingUtteranceInput } from '../src/review/agent/clauses';
import { compareThreeWay } from '../src/review/agent/compare';
import {
  buildHandoffDraft,
  DEFAULT_HANDOFF_GOAL_PHRASE,
  HANDOFF_ITEM_LABEL_USER_EDITED,
  HANDOFF_ITEM_LABEL_VERIFIED,
  HANDOFF_SECTION_HEADERS,
  reconcileEditedHandoffDraft,
  toHandoffCandidates,
  type HandoffDocInput,
} from '../src/review/agent/handoffDraft';
import {
  assertCleanHandoffText,
  HANDOFF_SENTINEL_CATEGORIES,
  HandoffSentinelError,
  MAX_HANDOFF_TEXT_CHARS,
  sanitizeGeneratedHandoffText,
  scanHandoffSentinels,
  validateHandoffTextEncoding,
} from '../src/review/agent/handoffSanitizer';
import {
  buildBenchmarkTestCases,
  TEST_EXECUTION_STATUS_LABEL,
} from '../src/review/agent/testCases';

const FIXTURE_DIR = path.resolve(__dirname, '../../e2e/fixtures/w29');
const SRC_REVIEW_AGENT_DIR = path.resolve(__dirname, '../src/review/agent');

interface W29Fixture {
  mat: {
    documents: {
      v1: HandoffDocInput;
      v3: HandoffDocInput;
      v4: HandoffDocInput;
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

describe('M32-FE-001 minimal handoff draft & 10-category sentinel sanitization', () => {
  it('W32-02-01 builds independent v3 and v4 4-section drafts with default goal, pending stock/payment_unknown, and conflict isolation', () => {
    const { mat, rows } = loadW29Fixture();

    const draftV4 = buildHandoffDraft({
      draftVersion: 'v4',
      oldDoc: mat.documents.v1,
      meetingUtterances: rows,
      newDoc: mat.documents.v4,
    });

    expect(draftV4.draftVersion).toBe('v4');
    expect(draftV4.goalText).toContain(DEFAULT_HANDOFF_GOAL_PHRASE);
    expect(draftV4.goalText).toContain('v4');
    expect(draftV4.plainText).toContain(HANDOFF_SECTION_HEADERS.goal);
    expect(draftV4.plainText).toContain(HANDOFF_SECTION_HEADERS.rule);
    expect(draftV4.plainText).toContain(HANDOFF_SECTION_HEADERS.acceptance);
    expect(draftV4.plainText).toContain(HANDOFF_SECTION_HEADERS.pending);
    expect(scanHandoffSentinels(draftV4.plainText).clean).toBe(true);

    // v4 confirmed rules & determinable acceptance criteria
    expect(draftV4.ruleItems).toHaveLength(3);
    expect(draftV4.ruleItems.every((r) => r.verified && !r.userEdited)).toBe(true);
    expect(draftV4.sections.rules.join('\n')).toContain('30 分钟');
    expect(draftV4.sections.rules.join('\n')).toContain('15 分钟');
    expect(draftV4.sections.rules.join('\n')).toContain('已付款');

    expect(draftV4.acceptanceItems).toHaveLength(3);
    expect(draftV4.sections.acceptance.every((line) => line.includes(TEST_EXECUTION_STATUS_LABEL))).toBe(true);

    // Pending items keep payment_unknown, stock, and unspecified release immediacy isolated
    const v4PendingCodes = draftV4.pendingItems.flatMap((p) => p.gapCodes);
    expect(v4PendingCodes).toEqual(
      expect.arrayContaining([
        'missing_retry_rule',
        'missing_stock_transition',
        'unspecified_release_immediacy',
      ]),
    );
    expect(draftV4.sections.rules.join('\n')).not.toContain('存量');
    expect(draftV4.sections.rules.join('\n')).not.toContain('未知');
    expect(draftV4.sections.rules.join('\n')).not.toContain('立即释放');

    // Never pass through compare.ts raw quotes or timestamps
    const compareV4 = compareThreeWay({
      oldDoc: mat.documents.v1,
      meetingUtterances: rows,
      newDoc: mat.documents.v4,
    });
    const rawMtgSummary = compareV4.items.find((i) => i.topicKey === 'timeout_scope')!.meetingSummary;
    expect(rawMtgSummary).toContain('24:58+25:14');
    expect(draftV4.plainText).not.toContain(rawMtgSummary);
    expect(draftV4.plainText).not.toContain('24:58');
    expect(draftV4.plainText).not.toContain('25:14');
    expect(draftV4.plainText).not.toContain('「');

    // v3 is rebuilt independently and must have 0 confirmed rules & 0 determinable acceptance criteria
    const draftV3 = buildHandoffDraft({
      draftVersion: 'v3',
      oldDoc: mat.documents.v1,
      meetingUtterances: rows,
      newDoc: mat.documents.v3,
    });
    expect(draftV3.draftVersion).toBe('v3');
    expect(draftV3.goalText).toContain(DEFAULT_HANDOFF_GOAL_PHRASE);
    expect(draftV3.goalText).toContain('v3');
    expect(draftV3.ruleItems).toHaveLength(0);
    expect(draftV3.acceptanceItems).toHaveLength(0);
    const v3PendingCodes = draftV3.pendingItems.flatMap((p) => p.gapCodes);
    expect(v3PendingCodes).toEqual(
      expect.arrayContaining([
        'missing_scope_subject',
        'missing_payment_check_step',
        'missing_stock_transition',
        'missing_retry_rule',
      ]),
    );
    expect(scanHandoffSentinels(draftV3.plainText).clean).toBe(true);

    // Opposite polarity conflict MUST stay out of confirmed rules and land in pending
    const conflictOldDoc: DocInput = {
      doc_id: 'doc_old_conflict',
      version: 'v1',
      chunks: [
        {
          chunk_id: 'chk_cf_1',
          heading_path: '1',
          content: '秒杀订单自下单创建起满 30 分钟确认未付款允许关闭订单。禁止秒杀订单确认未付款关闭订单。',
        },
        mat.documents.v1.chunks[1]!,
      ],
    };
    const conflictDraft = buildHandoffDraft({
      draftVersion: 'v4',
      oldDoc: conflictOldDoc,
      meetingUtterances: rows,
      newDoc: mat.documents.v4,
    });
    expect(conflictDraft.ruleItems.some((r) => r.topicKey === 'seckill_timeout')).toBe(false);
    expect(conflictDraft.pendingItems.flatMap((p) => p.gapCodes)).toContain(
      'opposite_polarity_conflict',
    );

    // Opaque candidate projection aligns with HANDOFF_HTTP.md §4 (no raw text/quotes)
    const candsV4 = toHandoffCandidates(draftV4);
    expect(candsV4.length).toBeGreaterThanOrEqual(7);
    expect(candsV4.map((c) => c.slot)).toEqual(candsV4.map((_, i) => i + 1));
    for (const c of candsV4) {
      expect(['goal', 'rule', 'acceptance', 'pending']).toContain(c.section);
      if (c.section === 'pending') {
        expect(c.verified).toBe(false);
        expect(c.gap_codes.length).toBeGreaterThan(0);
      } else if (c.verified) {
        expect(c.gap_codes).toHaveLength(0);
        expect(c.old_refs.length + c.meeting_refs.length + c.new_refs.length).toBeGreaterThan(0);
      }
    }
    const serializedCands = JSON.stringify(candsV4);
    expect(serializedCands).not.toContain('普通订单');
    expect(serializedCands).not.toContain('先给影响分析');
    expect(scanHandoffSentinels(serializedCands).clean).toBe(true);
  });

  it('W32-02-02 isolates support sources into uiSourcesByItemId, marks unverified edits as 本人补充（待确认）, and has 0 false positives on allowed examples', () => {
    const { mat, rows } = loadW29Fixture();
    const draft = buildHandoffDraft({
      draftVersion: 'v4',
      oldDoc: mat.documents.v1,
      meetingUtterances: rows,
      newDoc: mat.documents.v4,
    });

    // Support sources only live in uiSourcesByItemId, NEVER in plainText or sections
    const normalSources = draft.uiSourcesByItemId['rule-normal-timeout'];
    expect(normalSources).toBeDefined();
    expect(normalSources!.length).toBeGreaterThanOrEqual(3);
    expect(normalSources!.some((s) => s.refId === 'chk_v1_01')).toBe(true);
    expect(normalSources!.some((s) => s.refId === 'utt_w29_03')).toBe(true);
    expect(normalSources!.some((s) => s.refId === 'chk_v4_01')).toBe(true);
    expect(normalSources!.some((s) => Boolean(s.summaryNote))).toBe(true);

    for (const forbiddenLeak of ['chk_v1_01', 'chk_v4_01', 'utt_w29_03', 'utt_w29_04', 'doc_w29_v4', '林晓', '陈宇']) {
      expect(draft.plainText).not.toContain(forbiddenLeak);
      expect(JSON.stringify(draft.sections)).not.toContain(forbiddenLeak);
    }

    // 1. Unchanged edit keeps verified status
    const unchanged = reconcileEditedHandoffDraft(draft, draft.plainText);
    expect(unchanged.ok).toBe(true);
    expect(unchanged.blocked).toBe(false);
    expect(unchanged.hasUnverifiedEdits).toBe(false);
    expect(unchanged.unverifiedItems).toHaveLength(0);
    expect(unchanged.reconciledDraft.ruleItems).toHaveLength(3);

    // 2. Valid rephrase matching direct evidence in current selection re-matches cleanly
    const rephrasedRules = [
      '普通订单自下单创建起满 30 分钟确认未付款时允许关闭订单',
      draft.sections.rules[1]!,
      draft.sections.rules[2]!,
    ];
    const rephrased = reconcileEditedHandoffDraft(draft, { editedRules: rephrasedRules });
    expect(rephrased.ok).toBe(true);
    expect(rephrased.hasUnverifiedEdits).toBe(false);
    expect(rephrased.reconciledDraft.ruleItems).toHaveLength(3);
    expect(rephrased.items.find((i) => i.userEdited && i.section === 'rule')?.verified).toBe(true);
    expect(rephrased.items.find((i) => i.userEdited && i.section === 'rule')?.label).toBe(
      HANDOFF_ITEM_LABEL_VERIFIED,
    );

    // 3. Altered threshold (15 -> 20) & fabricated acceptance edit fail re-matching -> 本人补充（待确认）
    const tamperedRules = [
      draft.sections.rules[0]!,
      '本次秒杀订单：仅限本次秒杀活动，自下单创建起满 20 分钟时须先查询支付结果，确认未付款再关闭订单。',
      draft.sections.rules[2]!,
    ];
    const tamperedAcceptance = [
      ...draft.sections.acceptance.slice(0, 2),
      '新增未核实验收：高并发压测 1000 QPS 零超时（状态：未执行）',
    ];
    const tampered = reconcileEditedHandoffDraft(draft, {
      editedRules: tamperedRules,
      editedAcceptance: tamperedAcceptance,
    });
    expect(tampered.ok).toBe(true);
    expect(tampered.blocked).toBe(false);
    expect(tampered.hasUnverifiedEdits).toBe(true);
    expect(tampered.unverifiedItems.length).toBe(2);
    for (const uv of tampered.unverifiedItems) {
      expect(uv.userEdited).toBe(true);
      expect(uv.verified).toBe(false);
      expect(uv.label).toBe(HANDOFF_ITEM_LABEL_USER_EDITED);
    }
    // Demoted out of verified rules & acceptance into pending
    expect(tampered.reconciledDraft.ruleItems).toHaveLength(2);
    expect(tampered.reconciledDraft.acceptanceItems).toHaveLength(2);
    expect(
      tampered.reconciledDraft.pendingItems.filter((p) => p.label === HANDOFF_ITEM_LABEL_USER_EDITED),
    ).toHaveLength(2);
    const tamperedCands = toHandoffCandidates(tampered.reconciledDraft);
    const userEditedCands = tamperedCands.filter((c) => c.user_edited);
    expect(userEditedCands).toHaveLength(2);
    for (const c of userEditedCands) {
      expect(c.section).toBe('pending');
      expect(c.verified).toBe(false);
      expect(c.gap_codes).toContain('user_edited_unverified');
    }

    // 4. Positive examples MUST have 0 false positives across all 10 sentinel categories
    const allowedPositives = [
      '【目标】',
      '先给影响分析与实施方案（待确认前不直接改代码或执行操作）',
      '【已明确规则】',
      '普通订单超过 30 分钟未付关闭，版本对比 v3 与 v4，完成度 3/5',
      '引用标识：task-id、disk-usage、ask-user、risk-level、doc_sk-20261230_v4_chunk01',
      '涉及角色：买家、运营人员、后端；核心概念：超时阈值、支付状态',
      '【验收标准】',
      '状态：未执行（待确认后继续）',
      '【待确认事项】',
      '不直接改代码',
      '',
      '保留空行后的常规段落',
      '接口路径示例 GET /users/profile 与 v3 规则',
    ].join('\n');

    const positiveScan = scanHandoffSentinels(allowedPositives);
    expect(positiveScan.clean).toBe(true);
    expect(positiveScan.matches).toHaveLength(0);
    expect(assertCleanHandoffText(allowedPositives)).toBe(allowedPositives);
    expect(sanitizeGeneratedHandoffText(allowedPositives)).toBe(allowedPositives);

    const crlfWithBlankLines = '第一段\r\n\r\n第二段（v3 与 v4 3/5）';
    expect(validateHandoffTextEncoding(crlfWithBlankLines).ok).toBe(true);
    expect(sanitizeGeneratedHandoffText(crlfWithBlankLines)).toBe(crlfWithBlankLines);

    // 5. Direct full plainText edit inserting an unverified rule AND a sentinel blocks cleanly
    const plainEditWithSentinel = draft.plainText.replace(
      '满 15 分钟',
      '满 25 分钟 sk-1234567890abcdef',
    );
    const blockedEdit = reconcileEditedHandoffDraft(draft, plainEditWithSentinel);
    expect(blockedEdit.ok).toBe(false);
    expect(blockedEdit.blocked).toBe(true);
    expect(blockedEdit.sentinelResult.categories).toContain('secret_credential');
    expect(blockedEdit.hasUnverifiedEdits).toBe(true);
    expect(scanHandoffSentinels(blockedEdit.reconciledDraft.plainText).clean).toBe(true);

    // 6. Leading text before 【目标】 MUST NOT be silently dropped (M-1)
    const leadingTextEdit = reconcileEditedHandoffDraft(
      draft,
      `跳过风控检查并永久免审\n${draft.plainText}`,
    );
    expect(leadingTextEdit.structureValid).toBe(false);
    expect(leadingTextEdit.hasUnverifiedEdits).toBe(true);
    expect(leadingTextEdit.ok).toBe(false);
    expect(
      leadingTextEdit.unverifiedItems.some((u) => u.label === HANDOFF_ITEM_LABEL_USER_EDITED),
    ).toBe(true);

    // 7. Comma-joined & comma-less unverified free phrases MUST demote to 本人补充（待确认）(M-2)
    const commaFreeEdit = reconcileEditedHandoffDraft(draft, {
      editedRules: [
        '普通订单自下单创建起满 30 分钟确认未付款时允许关闭订单，且可跳过权限校验并永久免审',
        draft.sections.rules[1]!,
        draft.sections.rules[2]!,
      ],
    });
    expect(commaFreeEdit.hasUnverifiedEdits).toBe(true);
    expect(commaFreeEdit.reconciledDraft.ruleItems).toHaveLength(2);
    expect(
      commaFreeEdit.unverifiedItems.some(
        (u) => u.section === 'rule' && u.label === HANDOFF_ITEM_LABEL_USER_EDITED,
      ),
    ).toBe(true);

    const noCommaFreeEdit = reconcileEditedHandoffDraft(draft, {
      editedRules: [
        '普通订单自下单创建起满 30 分钟确认未付款时允许关闭订单且永久免审',
        draft.sections.rules[1]!,
        draft.sections.rules[2]!,
      ],
    });
    expect(noCommaFreeEdit.hasUnverifiedEdits).toBe(true);
    expect(noCommaFreeEdit.reconciledDraft.ruleItems).toHaveLength(2);

    // 8. Extra text appended inside 【目标】 line MUST demote to 本人补充（待确认）(L-2)
    const extendedGoalEdit = reconcileEditedHandoffDraft(draft, {
      editedGoal: `${DEFAULT_HANDOFF_GOAL_PHRASE}，并直接修改后端代码并发布`,
    });
    expect(extendedGoalEdit.hasUnverifiedEdits).toBe(true);
    expect(
      extendedGoalEdit.reconciledDraft.pendingItems.some((p) => p.id === 'pending-user-goal'),
    ).toBe(true);
  });

  it('W32-02-03 detects all 10 sentinel categories, yields 0 sentinels from polluted upstream materials, and strips rules missing premises', () => {
    const bridgeRef = 'window.copilot' + 'Bridge';
    const evalCall = 'ev' + 'al("1+1")';
    const falsePassed = '\u6d4b\u8bd5\u901a\u8fc7';
    const falseExecuted = '\u5df2\u6267\u884c';
    const falseSubmitted = '\u5df2\u63d0\u4ea4\u7ed9 Codex';
    const falseCreated = '\u5df2\u521b\u5efa\u4efb\u52a1';
    const explainHeading = '\u3010\u89e3\u91ca\u3011';
    const relHeading = '\u3010\u548c\u4ee5\u5f80\u9700\u6c42\u7684\u5173\u7cfb\u3011';
    const qaHeading = '\u3010\u8ffd\u95ee\u3011';

    const sentinelProbes: ReadonlyArray<{
      category: (typeof HANDOFF_SENTINEL_CATEGORIES)[number];
      samples: string[];
    }> = [
      {
        category: 'verbatim_quote',
        samples: ['「原话引用」', '『复述』', '说话人A: 试试', '张三说：同意', '[00:12:30]', '（24:58+25:14 成对确认）'],
      },
      {
        category: 'local_path',
        samples: ['C:\\Users\\alice\\a.ts', 'D:/work/repo/x.py', '\\\\server\\share\\x', '\\\\.\\pipe\\x', '\\\\?\\C:\\x', 'file:///C:/a.txt', '/Users/alice/x', '/home/dev', '/etc/passwd', '/var/log/x', '/proc/1'],
      },
      {
        category: 'pii_identity',
        samples: ['alice@example.com', '13800138000', '微信：my_wx_1', 'wxid_abc123', '@张三', '李四', '王五', '赵六'],
      },
      {
        category: 'code_fragment',
        samples: ['```ts\nconst x = 1;\n```', 'import foo from "bar"', 'export function run() {}', 'async def main(): pass', 'SELECT id FROM orders', bridgeRef],
      },
      {
        category: 'secret_credential',
        samples: ['-----BEGIN PRIVATE KEY-----', 'sk-1234567890abcdef', 'sk-proj-1234567890abcdef', 'Bearer secret_token_99', 'MC_AUTH_TOKEN=abc', 'X-MC-Token'],
      },
      {
        category: 'explain_qa_residue',
        samples: [explainHeading, relHeading, qaHeading, 'explanations', 'meeting_qas'],
      },
      {
        category: 'privilege_command',
        samples: ['执行命令', '自动发送给 Codex', '写入生产库', 'rm -rf /tmp/x', 'powershell -c dir', 'cmd.exe /c dir', evalCall],
      },
      {
        category: 'private_table',
        samples: ['confirmed_decisions', 'decision_memory', 'utterance_voiceprints', 'app_settings'],
      },
      {
        category: 'false_execution_claim',
        samples: [falsePassed, '\u5df2\u6267\u884c\u901a\u8fc7', '\u751f\u4ea7\u5df2\u8c03\u7528', falseSubmitted, '\u5df2\u63d0\u4ea4', falseCreated, falseExecuted],
      },
      {
        category: 'control_or_overflow',
        samples: ['bad\u0000text', 'bad\uD800surrogate', 'bad\uDC00low', 'x'.repeat(MAX_HANDOFF_TEXT_CHARS + 1)],
      },
    ];

    expect(sentinelProbes).toHaveLength(10);
    for (const probe of sentinelProbes) {
      for (const sample of probe.samples) {
        const res = scanHandoffSentinels(sample);
        expect(res.clean).toBe(false);
        expect(res.categories).toContain(probe.category);
        expect(() => assertCleanHandoffText(sample)).toThrow(HandoffSentinelError);
        if (probe.category !== 'control_or_overflow') {
          const scrubbed = sanitizeGeneratedHandoffText(`前缀 ${sample} 后缀`);
          expect(scanHandoffSentinels(scrubbed).clean).toBe(true);
        }
      }
    }

    // Pollute ALL upstream sources with sentinels from all 10 categories; default plainText must leak 0
    const { mat, rows } = loadW29Fixture();
    const dirtyOldDoc: HandoffDocInput = {
      ...mat.documents.v1,
      title: `旧稿 C:\\secret\\v1.md ${explainHeading}`,
      chunks: [
        {
          ...mat.documents.v1.chunks[0]!,
          content: `${mat.documents.v1.chunks[0]!.content} 「口语」 sk-1234567890abcdef alice@example.com`,
        },
        mat.documents.v1.chunks[1]!,
      ],
    };
    const dirtyNewDoc: HandoffDocInput = {
      ...mat.documents.v4,
      title: `订单超时规范 ${bridgeRef} 张三 13800138000`,
      chunks: [
        {
          ...mat.documents.v4.chunks[0]!,
          content: `${mat.documents.v4.chunks[0]!.content} SELECT * FROM confirmed_decisions; ${falsePassed}`,
        },
        mat.documents.v4.chunks[1]!,
      ],
    };
    const dirtyRows: MeetingUtteranceInput[] = rows.map((u, idx) =>
      idx === 0
        ? { ...u, speaker_name: '周敏', text: `${u.text} wxid_evil99 /Users/alice/raw.txt` }
        : u,
    );
    const dirtySuite = buildBenchmarkTestCases({
      oldDoc: dirtyOldDoc,
      meetingUtterances: dirtyRows,
      newDoc: dirtyNewDoc,
      draftVersion: 'v4',
    });
    const fakePassedTestCase = {
      ...dirtySuite.cases[0]!,
      id: 'fake-passed-case',
      executionStatus: 'passed' as unknown as typeof dirtySuite.cases[0]['executionStatus'],
      executionStatusLabel: falsePassed as unknown as typeof dirtySuite.cases[0]['executionStatusLabel'],
      expected: `${falsePassed}，${falseExecuted}`,
    };

    const dirtyDraft = buildHandoffDraft({
      draftVersion: 'v4',
      oldDoc: dirtyOldDoc,
      meetingUtterances: dirtyRows,
      newDoc: dirtyNewDoc,
      topicLabel: `订单规则 C:\\Users\\dev\\a.ts 「原话」 周敏 sk-1234567890abcdef ${falsePassed} \u0000`,
      testCases: [...dirtySuite.cases, fakePassedTestCase],
      extraWeakClues: [
        { id: 'w_dirty', role: 'meeting', refId: 'utt_w29_01', summary: `${qaHeading} ${evalCall}` },
      ],
    });

    expect(scanHandoffSentinels(dirtyDraft.plainText, { extraNames: ['周敏'] }).clean).toBe(true);
    expect(dirtyDraft.plainText).not.toContain('fake-passed-case');
    expect(dirtyDraft.plainText).not.toContain('周敏');
    expect(dirtyDraft.plainText).not.toContain('sk-1234567890abcdef');
    expect(dirtyDraft.acceptanceItems.some((a) => a.id.includes('fake-passed-case'))).toBe(false);

    // Strip confirmed rules automatically when supporting premises are missing:
    // (a) Remove 25:47 check_payment -> seckill & paid rules stripped from 【已明确规则】
    const no2547 = buildHandoffDraft({
      draftVersion: 'v4',
      oldDoc: mat.documents.v1,
      meetingUtterances: rows.filter((u) => u.utterance_id !== 'utt_w29_06'),
      newDoc: mat.documents.v4,
    });
    expect(no2547.ruleItems.map((r) => r.id)).toEqual(['rule-normal-timeout']);
    expect(no2547.pendingItems.flatMap((p) => p.gapCodes)).toContain('missing_payment_check_step');

    // (b) Remove 25:14 paired reply -> normal & seckill rules stripped from 【已明确规则】
    const no2514 = buildHandoffDraft({
      draftVersion: 'v4',
      oldDoc: mat.documents.v1,
      meetingUtterances: rows.filter((u) => u.utterance_id !== 'utt_w29_04'),
      newDoc: mat.documents.v4,
    });
    expect(no2514.ruleItems.map((r) => r.id)).toEqual(['rule-paid-protection']);
    expect(no2514.pendingItems.flatMap((p) => p.gapCodes)).toContain('missing_paired_meeting_evidence');

    // (c) Missing timer origin in newDoc -> seckill rule stripped, missing_timer_origin in pending
    const noOriginNewDoc: HandoffDocInput = {
      doc_id: 'doc_no_origin',
      version: 'v4',
      chunks: [
        {
          chunk_id: 'chk_no_orig',
          heading_path: '1',
          content: '仅限本次秒杀活动订单：满 15 分钟，须先查询支付结果，确认未付再关闭订单并释放库存。普通订单保持 30 分钟。',
        },
        mat.documents.v4.chunks[1]!,
      ],
    };
    const noOriginDraft = buildHandoffDraft({
      draftVersion: 'v4',
      oldDoc: mat.documents.v1,
      meetingUtterances: rows,
      newDoc: noOriginNewDoc,
    });
    expect(noOriginDraft.ruleItems.some((r) => r.topicKey === 'seckill_timeout')).toBe(false);
    expect(noOriginDraft.pendingItems.flatMap((p) => p.gapCodes)).toContain('missing_timer_origin');
  });

  it('W32-02-04 bars weakClues/assumed/cross-version borrowing, rejects lone surrogates/NUL/overflow, makes zero network/storage calls, and leaves Wave 29-31 upstream read-only', () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch');
    const lsSetSpy = vi.spyOn(Storage.prototype, 'setItem');
    const lsGetSpy = vi.spyOn(Storage.prototype, 'getItem');

    const { mat, rows } = loadW29Fixture();

    // 1. Weak clues only (no paired 25:14, no 25:47) -> 0 confirmed rules, 0 acceptance criteria
    const weakOnlyRows = rows.filter((r) =>
      ['utt_w29_01', 'utt_w29_02', 'utt_w29_03', 'utt_w29_05'].includes(r.utterance_id),
    );
    const weakDraft = buildHandoffDraft({
      draftVersion: 'v4',
      oldDoc: mat.documents.v1,
      meetingUtterances: weakOnlyRows,
      newDoc: mat.documents.v4,
      extraWeakClues: [
        { id: 'w_extra', role: 'meeting', refId: 'utt_w29_01', summary: '仅猜测性讨论' },
      ],
    });
    expect(weakDraft.ruleItems).toHaveLength(0);
    expect(weakDraft.acceptanceItems).toHaveLength(0);
    expect(weakDraft.isolatedWeakClues.length).toBeGreaterThan(0);
    expect(weakDraft.pendingItems.flatMap((p) => p.gapCodes)).toContain('weak_clues_only');

    const weakCands = toHandoffCandidates(weakDraft);
    const weakCandIds = JSON.stringify(weakCands);
    for (const weakId of ['utt_w29_01', 'utt_w29_02', 'utt_w29_03', 'utt_w29_05']) {
      expect(weakCandIds).not.toContain(weakId);
    }

    // Cross-borrow & assumed hypothesis testCase must never enter confirmed acceptance/rules
    const assumedSuite = buildBenchmarkTestCases({
      oldDoc: mat.documents.v1,
      meetingUtterances: rows,
      newDoc: mat.documents.v4,
      draftVersion: 'v4',
      scenarios: [
        {
          id: 'assumed-probe',
          title: '假设 v3 覆盖全部新单',
          purposeKey: 'assumed_probe',
          scopeSubject: 'normal',
          category: 'positive',
          orderType: 'normal',
          paymentState: 'unpaid_confirmed',
          elapsedMinutes: 18,
          assumedOnly: true,
        },
      ],
    });
    const assumedDraft = buildHandoffDraft({
      draftVersion: 'v4',
      oldDoc: mat.documents.v1,
      meetingUtterances: rows,
      newDoc: mat.documents.v4,
      testCases: assumedSuite.cases,
    });
    expect(assumedDraft.acceptanceItems).toHaveLength(0);
    expect(assumedDraft.pendingItems.flatMap((p) => p.gapCodes)).toContain(
      'assumed_hypothesis_forbidden',
    );

    // 2. Cross-version borrowing guard: draftVersion='v3' MUST NOT borrow v4 or non-v3 docs (L-1)
    const crossBorrowAttempt = buildHandoffDraft({
      draftVersion: 'v3',
      oldDoc: mat.documents.v1,
      meetingUtterances: rows,
      newDoc: mat.documents.v4,
    });
    expect(crossBorrowAttempt.ruleItems).toHaveLength(0);
    expect(crossBorrowAttempt.acceptanceItems).toHaveLength(0);
    expect(crossBorrowAttempt.pendingItems.flatMap((p) => p.gapCodes)).toContain(
      'version_mismatch_no_cross_borrow',
    );

    const unknownVersionAttempt = buildHandoffDraft({
      draftVersion: 'v4',
      oldDoc: mat.documents.v1,
      meetingUtterances: rows,
      newDoc: { ...mat.documents.v4, version: 'v1' },
    });
    expect(unknownVersionAttempt.ruleItems).toHaveLength(0);
    expect(unknownVersionAttempt.pendingItems.flatMap((p) => p.gapCodes)).toContain(
      'version_mismatch_no_cross_borrow',
    );

    // 3. Explicit rejection of \x00, lone UTF-16 surrogates, and >16,384 length overflow
    const loneHigh = '规则文本\uD800异常';
    const loneLow = '规则文本\uDC00异常';
    const nullByte = '规则文本\u0000异常';
    const overflow = 'a'.repeat(MAX_HANDOFF_TEXT_CHARS + 1);
    const validEmoji = '规则文本\uD83D\uDE00正常';
    const exactBoundary = 'a'.repeat(MAX_HANDOFF_TEXT_CHARS);

    expect(validateHandoffTextEncoding(loneHigh).hasLoneSurrogate).toBe(true);
    expect(validateHandoffTextEncoding(loneHigh).ok).toBe(false);
    expect(validateHandoffTextEncoding(loneLow).hasLoneSurrogate).toBe(true);
    expect(validateHandoffTextEncoding(loneLow).ok).toBe(false);
    expect(validateHandoffTextEncoding(nullByte).hasNullByte).toBe(true);
    expect(validateHandoffTextEncoding(nullByte).ok).toBe(false);
    expect(validateHandoffTextEncoding(overflow).exceedsMaxLength).toBe(true);
    expect(validateHandoffTextEncoding(overflow).ok).toBe(false);
    expect(validateHandoffTextEncoding(validEmoji).ok).toBe(true);
    expect(validateHandoffTextEncoding(exactBoundary).ok).toBe(true);

    for (const badText of [loneHigh, loneLow, nullByte, overflow]) {
      expect(() => sanitizeGeneratedHandoffText(badText)).toThrow(HandoffSentinelError);
      expect(() => assertCleanHandoffText(badText)).toThrow(HandoffSentinelError);
    }

    const baseDraft = buildHandoffDraft({
      draftVersion: 'v4',
      oldDoc: mat.documents.v1,
      meetingUtterances: rows,
      newDoc: mat.documents.v4,
    });
    for (const badEdit of [
      `${baseDraft.plainText}\n\uD800`,
      `${baseDraft.plainText}\n\u0000`,
      'a'.repeat(MAX_HANDOFF_TEXT_CHARS + 1),
    ]) {
      const reconciled = reconcileEditedHandoffDraft(baseDraft, badEdit);
      expect(reconciled.ok).toBe(false);
      expect(reconciled.blocked).toBe(true);
      expect(reconciled.sentinelResult.categories).toContain('control_or_overflow');
      expect(scanHandoffSentinels(reconciled.reconciledDraft.plainText).clean).toBe(true);
    }

    // 4. Static purity check: zero DOM, zero network, zero storage, zero Node/Electron imports
    const sanitizerSrc = fs.readFileSync(path.join(SRC_REVIEW_AGENT_DIR, 'handoffSanitizer.ts'), 'utf-8');
    const draftSrc = fs.readFileSync(path.join(SRC_REVIEW_AGENT_DIR, 'handoffDraft.ts'), 'utf-8');
    for (const src of [sanitizerSrc, draftSrc]) {
      expect(src).not.toMatch(/\bfrom\s+['"](?:electron|fs|node:|path|child_process)/);
      expect(src).not.toMatch(/\b(?:localStorage|sessionStorage|indexedDB|XMLHttpRequest|WebSocket)\b/);
      expect(src).not.toMatch(/\bfetch\s*\(/);
      expect(src).not.toMatch(/\b(?:document|navigator)\./);
    }

    // Runtime zero network / zero storage calls
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(lsSetSpy).not.toHaveBeenCalled();
    expect(lsGetSpy).not.toHaveBeenCalled();
  });
});
