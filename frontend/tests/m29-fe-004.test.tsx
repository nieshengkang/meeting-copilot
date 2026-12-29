/**
 * Wave 29 Batch III tests for `M29-FE-004` (W29-07-01 .. W29-07-04).
 *
 * Cross-checks `runMatrix126()` against `planning/ccr/CCR-034/COUNTERFACTUALS.csv`
 * (NEVER reads `tools/eval/w29/gold`).
 */

import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { evaluateThreshold, MAX_RULE_SECONDS, validateAndNormalizeRule } from '../src/review/agent/evaluate';
import { evaluateScenario, runMatrix126 } from '../src/review/agent/scenarios';

const CSV_PATH = path.resolve(__dirname, '../../planning/ccr/CCR-034/COUNTERFACTUALS.csv');

function parseCounterfactualsCsv(): Array<Record<string, string>> {
  const raw = fs.readFileSync(CSV_PATH, 'utf-8').replace(/^\ufeff/, '');
  const lines = raw.split(/\r?\n/).filter((ln) => ln.trim().length > 0);
  const parseLine = (line: string) =>
    line
      .split(',')
      .map((cell) => cell.trim().replace(/^"|"$/g, ''));
  const headers = parseLine(lines[0]!);
  return lines.slice(1).map((line) => {
    const vals = parseLine(line);
    const row: Record<string, string> = {};
    headers.forEach((h, i) => {
      row[h] = vals[i] ?? '';
    });
    return row;
  });
}

describe('M29-FE-004 restricted DSL & 126-cell counterfactual engine', () => {
  it('W29-07-01 separates strict vs explicit hypothesis for v3 normal unpaid at 18 min', () => {
    const strictOnly = evaluateScenario({
      draft: 'v3',
      orderType: 'normal',
      paymentState: 'unpaid_confirmed',
      elapsedSeconds: 18 * 60,
      assumeV3AllNewOrders: false,
    });
    expect(strictOnly.strict).toEqual({
      meetingAction: '继续等待',
      draftAction: '需确认',
      comparison: '缺条件',
    });
    expect(strictOnly.assumed.enabled).toBe(false);
    expect(strictOnly.assumed.comparison).toBe('不适用');

    const withHypothesis = evaluateScenario({
      draft: 'v3',
      orderType: 'normal',
      paymentState: 'unpaid_confirmed',
      elapsedSeconds: 18 * 60,
      assumeV3AllNewOrders: true,
    });
    expect(withHypothesis.strict.comparison).toBe('缺条件');
    expect(withHypothesis.assumed.enabled).toBe(true);
    expect(withHypothesis.assumed.draftAction).toBe('关闭订单');
    expect(withHypothesis.assumed.comparison).toBe('冲突');
    expect(withHypothesis.assumed.taggedAssumed).toBe(true);
  });

  it('W29-07-02 matches COUNTERFACTUALS.csv 126/126 cell-for-cell', () => {
    const csvRows = parseCounterfactualsCsv();
    expect(csvRows).toHaveLength(126);

    const matrix = runMatrix126();
    expect(matrix).toHaveLength(126);

    const v3Conflicts: string[] = [];
    const v4Conflicts: string[] = [];
    for (let i = 0; i < 126; i += 1) {
      const cell = matrix[i]!;
      const expected = csvRows[i]!;
      expect(cell.cellId).toBe(expected['编号']);
      expect(cell.result.strict.meetingAction).toBe(expected['D06A会议动作']);
      expect(cell.result.strict.draftAction).toBe(expected['D06A新稿动作']);
      expect(cell.result.strict.comparison).toBe(expected['严格对照']);
      expect(cell.result.assumed.draftAction).toBe(expected['显式假设v3含全部新增订单后新稿动作']);
      expect(cell.result.assumed.comparison).toBe(expected['假设对照']);
      expect(cell.result.stockTransition).toBe(expected['存量过渡']);

      if (cell.input.draft === 'v3' && cell.result.assumed.comparison === '冲突') {
        v3Conflicts.push(cell.cellId);
      }
      if (cell.input.draft === 'v4' && cell.result.assumed.comparison === '冲突') {
        v4Conflicts.push(cell.cellId);
      }
    }

    expect(v3Conflicts).toEqual(['CF-003', 'CF-004', 'CF-005']);
    expect(v4Conflicts).toEqual([]);
  });

  it('W29-07-03 enforces paid priority, never closes unknown payment, and flags stock transition', () => {
    const paidStock = evaluateScenario({
      draft: 'v4',
      orderType: 'stock',
      paymentState: 'paid',
      elapsedSeconds: 35 * 60,
    });
    expect(paidStock.strict.draftAction).toBe('保留订单');
    expect(paidStock.stockTransition).toBe('待确认');

    const unknownExpired = evaluateScenario({
      draft: 'v4',
      orderType: 'seckill',
      paymentState: 'payment_unknown',
      elapsedSeconds: 900,
    });
    expect(unknownExpired.strict.draftAction).toBe('无法判定');
    expect(unknownExpired.missingConditions).toContain('missing_retry_rule');

    const racePaid900 = evaluateScenario({
      draft: 'v4',
      orderType: 'seckill',
      paymentState: 'paid',
      elapsedSeconds: 900,
    });
    expect(racePaid900.strict.draftAction).toBe('保留订单');

    const racePaid1800 = evaluateScenario({
      draft: 'v4',
      orderType: 'normal',
      paymentState: 'paid',
      elapsedSeconds: 1800,
    });
    expect(racePaid1800.strict.draftAction).toBe('保留订单');
  });

  it('W29-07-04 verifies exact second-level boundaries and rejects all malformed/injected DSL rules', () => {
    const cases: Array<[order: 'seckill' | 'normal', sec: number, expected: string]> = [
      ['seckill', 899, '继续等待'],
      ['seckill', 900, '关闭订单'],
      ['seckill', 901, '关闭订单'],
      ['normal', 1799, '继续等待'],
      ['normal', 1800, '关闭订单'],
      ['normal', 1801, '关闭订单'],
    ];
    for (const [orderType, elapsedSeconds, expected] of cases) {
      const res = evaluateScenario({
        draft: 'v4',
        orderType,
        paymentState: 'unpaid_confirmed',
        elapsedSeconds,
      });
      expect(res.strict.draftAction).toBe(expected);
    }

    // Missing origin & comparator
    expect(
      validateAndNormalizeRule({ field: 'elapsed', op: 'gte', value: 15, unit: 'min', origin: null }),
    ).toEqual({ ok: false, kind: 'missing_condition', code: 'missing_timer_origin' });
    expect(
      validateAndNormalizeRule({ field: 'elapsed', op: null, value: 15, unit: 'min', origin: 'order_created' }),
    ).toEqual({ ok: false, kind: 'missing_condition', code: 'missing_comparator' });

    // Mixed/missing unit
    expect(
      validateAndNormalizeRule({ field: 'elapsed', op: 'gte', value: 15, unit: 's+min', origin: 'order_created' }),
    ).toEqual({ ok: false, kind: 'reject', code: 'ambiguous_unit' });
    expect(
      validateAndNormalizeRule({ field: 'elapsed', op: 'gte', value: 15, origin: 'order_created' }),
    ).toEqual({ ok: false, kind: 'reject', code: 'ambiguous_unit' });

    // NaN / Infinity / negative / overflow
    for (const badVal of [NaN, Infinity, -Infinity, -1, MAX_RULE_SECONDS + 1]) {
      expect(
        validateAndNormalizeRule({ field: 'elapsed', op: 'gte', value: badVal, unit: 's', origin: 'order_created' }),
      ).toEqual({ ok: false, kind: 'reject', code: 'invalid_value' });
    }

    // Multi-scope & script injection strings rejected as inert data
    expect(
      validateAndNormalizeRule({ field: 'elapsed', scopes: ['seckill', 'normal'], op: 'gte', value: 15, unit: 'min', origin: 'order_created' }),
    ).toEqual({ ok: false, kind: 'reject', code: 'ambiguous_scope' });
    expect(
      validateAndNormalizeRule({ expr: 'ev' + 'al("1+1")' }),
    ).toEqual({ ok: false, kind: 'reject', code: 'disallowed_node' });
    expect(
      validateAndNormalizeRule({ field: 'elapsed', op: 'gte', value: 1, unit: 'min', origin: 'new Func' + 'tion("return 1")' }),
    ).toEqual({ ok: false, kind: 'reject', code: 'disallowed_node' });
    expect(
      evaluateThreshold({ field: 'elapsed', op: 'gte', value: 15, unit: 'min', origin: 'order_created' }, -5),
    ).toEqual({ ok: false, kind: 'reject', code: 'invalid_value' });
  });
});
