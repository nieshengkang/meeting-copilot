/**
 * Wave 29 Batch III tests for `M29-FE-002` (W29-04-01 .. W29-04-04).
 */

import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { extractDocumentClauses, extractMeetingClauses, MAX_WEAK_CLUES } from '../src/review/agent/clauses';
import { compareThreeWay } from '../src/review/agent/compare';

const FIXTURE_DIR = path.resolve(__dirname, '../../e2e/fixtures/w29');

function loadW29Fixture() {
  const mat = JSON.parse(fs.readFileSync(path.join(FIXTURE_DIR, 'materials.json'), 'utf-8'));
  const rows = fs
    .readFileSync(path.join(FIXTURE_DIR, 'transcript.jsonl'), 'utf-8')
    .split('\n')
    .filter((ln) => ln.trim())
    .map((ln) => JSON.parse(ln));
  return { mat, rows };
}

describe('M29-FE-002 six-dimension clause extraction & attribution', () => {
  it.each([
    ['15 分钟', '900 秒', 'verified'],
    ['30 分钟', '45 分钟', 'conflict'],
    ['确认未付', '确认已支付', 'conflict'],
    ['确认未付再关闭', '确认未付禁止关闭', 'conflict'],
    ['自下单创建起', '', 'insufficient'],
    ['满 15', '15', 'insufficient'],
  ])('checks %s → %s against the paired decision by order type', (before, after, verdict) => {
    const { mat, rows } = loadW29Fixture();
    const doc = mat.documents.v4;
    doc.chunks[0].content = doc.chunks[0].content.replace(before, after);
    const {items} = compareThreeWay({oldDoc: mat.documents.v1, meetingUtterances: rows, newDoc: doc});
    const item = items.find((i) => i.topicKey === 'timeout_scope')!;
    expect(item.verdict).toBe(verdict);
    if (verdict !== 'verified') expect(item.gapCodes.length).toBeGreaterThan(0);
  });

  it('detects an explicit comparator mismatch and a forbidden immediate release', () => {
    const { mat, rows } = loadW29Fixture();
    rows[2].text = rows[2].text.replace('15 分钟', '超过 15 分钟');
    const doc = mat.documents.v4;
    doc.chunks[0].content = doc.chunks[0].content.replace('并释放库存', '。关单后禁止立即释放库存');
    const {items} = compareThreeWay({oldDoc: mat.documents.v1, meetingUtterances: rows, newDoc: doc});
    expect(items.find((i) => i.topicKey === 'timeout_scope')?.gapCodes).toContain('comparator_conflict');
    expect(items.find((i) => i.topicKey === 'release_inventory_immediacy')?.status).toBe('conflict');
  });

  it('W29-04-01 pairs 24:58+25:14, isolates 25:47 check_payment & 26:02 pending', () => {
    const { rows } = loadW29Fixture();
    const { clauses } = extractMeetingClauses(rows);

    const seckillClause = clauses.find((c) => c.subject === 'seckill' && c.action === 'close_order');
    const normalClause = clauses.find((c) => c.subject === 'normal' && c.action === 'close_order');
    expect(seckillClause?.pairedWith).toEqual(['utt_w29_03', 'utt_w29_04']);
    expect(seckillClause?.metric?.value).toBe(15);
    expect(normalClause?.pairedWith).toEqual(['utt_w29_03', 'utt_w29_04']);
    expect(normalClause?.metric?.value).toBe(30);

    const checkPay = clauses.find((c) => c.action === 'check_payment');
    expect(checkPay?.sourceRefs.map((r) => r.id)).toEqual(['utt_w29_06']);
    expect(checkPay?.sourceRefs[0]?.timeLabel).toBe('25:47');

    const pendingPlan = clauses.find((c) => c.action === 'defer_plan' && c.polarity === 'pending');
    expect(pendingPlan?.sourceRefs.map((r) => r.id)).toEqual(['utt_w29_07']);
    expect(pendingPlan?.sourceRefs[0]?.timeLabel).toBe('26:02');

    // Standalone 24:58 without 25:14 reply MUST NOT produce a paired decided clause
    const onlyQuestion = extractMeetingClauses([rows[2]]);
    expect(onlyQuestion.clauses.filter((c) => c.action === 'close_order')).toHaveLength(0);
    expect(onlyQuestion.weakClues.length).toBe(1);
  });

  it('W29-04-02 reports v3 gaps and clears them in v4 while keeping stock & unknown pending', () => {
    const { mat, rows } = loadW29Fixture();

    const r3 = compareThreeWay({
      oldDoc: mat.documents.v1,
      meetingUtterances: rows,
      newDoc: mat.documents.v3,
    });
    const v3Timeout = r3.items.find((i) => i.topicKey === 'timeout_scope');
    const v3PayCheck = r3.items.find((i) => i.topicKey === 'payment_check_before_close');
    expect(v3Timeout?.status).toBe('suspected_expansion');
    expect(v3Timeout?.gapCodes).toContain('missing_scope_subject');
    expect(v3PayCheck?.status).toBe('omission');
    expect(v3PayCheck?.gapCodes).toContain('missing_payment_check_step');
    expect(r3.items.length).toBeGreaterThan(4);

    const r4 = compareThreeWay({
      oldDoc: mat.documents.v1,
      meetingUtterances: rows,
      newDoc: mat.documents.v4,
    });
    const v4Timeout = r4.items.find((i) => i.topicKey === 'timeout_scope');
    const v4PayCheck = r4.items.find((i) => i.topicKey === 'payment_check_before_close');
    expect(v4Timeout?.gapCodes).not.toContain('missing_scope_subject');
    expect(v4Timeout?.status).toBe('reflected');
    expect(v4PayCheck?.gapCodes).not.toContain('missing_payment_check_step');
    expect(v4PayCheck?.status).toBe('reflected');

    // Persistent pending gaps stay visible in both v3 and v4
    for (const res of [r3, r4]) {
      expect(res.items.find((i) => i.topicKey === 'stock_transition')?.gapCodes).toContain('missing_stock_transition');
      expect(res.items.find((i) => i.topicKey === 'unknown_payment_retry')?.gapCodes).toContain('missing_retry_rule');
    }

    // Opaque candidate projection contains zero raw text/quotes
    const serialized = JSON.stringify(r3.toCandidates());
    expect(serialized).not.toContain('15 分钟');
    expect(serialized).not.toContain('先查支付');
    expect(serialized).not.toContain('并释放库存');
  });

  it('W29-04-03 keeps "并释放库存" immediacy unspecified and flags opposite polarities as conflict', () => {
    const docClauses = extractDocumentClauses(
      {
        doc_id: 'doc_rel',
        version: 'v3',
        chunks: [{ chunk_id: 'c1', heading_path: '1', content: '订单 15 分钟未付款自动关闭并释放库存。' }],
      },
      'new_doc',
    );
    const releaseClause = docClauses.find((c) => c.action === 'release_inventory');
    expect(releaseClause?.sequence?.immediacy).toBe('unspecified');

    const conflictRes = compareThreeWay({
      oldDoc: {
        doc_id: 'doc_old_conflict',
        version: 'v1',
        chunks: [
          {
            chunk_id: 'oc1',
            heading_path: '1',
            content: '秒杀订单未付款允许关闭订单。禁止秒杀订单未付款关闭订单。',
          },
        ],
      },
      meetingUtterances: [],
      newDoc: {
        doc_id: 'doc_new',
        version: 'v3',
        chunks: [{ chunk_id: 'nc1', heading_path: '1', content: '秒杀订单 15 分钟未付款自动关闭。' }],
      },
    });
    const conflictItem = conflictRes.items.find((i) => i.status === 'conflict');
    expect(conflictItem).toBeDefined();
    expect(conflictItem?.verdict).toBe('conflict');
    expect(conflictItem?.singleOldValue).toBeNull();
    // Ensure timeout_scope item itself also respects oldCloseOrderConflict and clears singleOldValue
    const timeoutOnConflict = conflictRes.items.find((i) => i.topicKey === 'timeout_scope');
    expect(timeoutOnConflict?.verdict).toBe('conflict');
    expect(timeoutOnConflict?.singleOldValue).toBeNull();
    expect(timeoutOnConflict?.gapCodes).toContain('opposite_polarity_conflict');

    // Dynamic dimensions check: partial clauses MUST NOT report all 6 hardcoded dimensions or fake `verified`
    const partialRes = compareThreeWay({
      oldDoc: { doc_id: 'doc_old_min', version: 'v1', chunks: [] },
      meetingUtterances: [],
      newDoc: {
        doc_id: 'doc_new_min',
        version: 'v4',
        chunks: [{ chunk_id: 'nc_p', heading_path: '1', content: '秒杀订单 15 分钟未付款自动关闭。' }],
      },
    });
    const partialTimeout = partialRes.items.find((i) => i.topicKey === 'timeout_scope');
    expect(partialTimeout).toBeDefined();
    expect(partialTimeout!.dimensions.length).toBeLessThan(6);
    expect(partialTimeout!.verdict).not.toBe('verified');
  });

  it('W29-04-04 caps weak clues at 3, isolates them from direct evidence, and rejects cross-object pairing', () => {
    const { mat, rows } = loadW29Fixture();
    const extraWeak = [
      { id: 'w1', role: 'meeting' as const, refId: 'u1', summary: '弱线索 1' },
      { id: 'w2', role: 'meeting' as const, refId: 'u2', summary: '弱线索 2' },
      { id: 'w3', role: 'meeting' as const, refId: 'u3', summary: '弱线索 3' },
      { id: 'w4', role: 'meeting' as const, refId: 'u4', summary: '弱线索 4' },
    ];
    const res = compareThreeWay({
      oldDoc: mat.documents.v1,
      meetingUtterances: rows,
      newDoc: mat.documents.v3,
      extraWeakClues: extraWeak,
    });
    const timeoutItem = res.items.find((i) => i.topicKey === 'timeout_scope')!;
    expect(timeoutItem.weakClues.length).toBeLessThanOrEqual(MAX_WEAK_CLUES);
    expect(timeoutItem.droppedWeakClueCount).toBeGreaterThan(0);
    // Weak clues never appear inside directOldRefs
    expect(timeoutItem.directOldRefs.every((r) => !['u1', 'u2', 'u3', 'u4'].includes(r.id))).toBe(true);

    const candidates = res.toCandidates();
    expect(candidates.every((c) => c.weak_clue_count <= MAX_WEAK_CLUES)).toBe(true);

    // Adjacent utterance about unrelated topic does NOT pair with 24:58 question
    const crossObj = extractMeetingClauses([
      rows[2], // 24:58 proposal question
      {
        row: 3,
        utterance_id: 'utt_other',
        speaker_id: 'spk_lin',
        speaker_name: '林晓',
        time_label: '25:10',
        start_ms: 1510000,
        end_ms: 1512000,
        text: '对，首页弹窗文案明天再改。',
      },
    ]);
    expect(crossObj.clauses.filter((c) => c.action === 'close_order')).toHaveLength(0);
  });

  it('emits non-empty refs for every candidate (v3/v4) and uses dynamic timeLabel in meetingSummary', () => {
    const { mat, rows } = loadW29Fixture();
    for (const draftKey of ['v3', 'v4'] as const) {
      const res = compareThreeWay({
        oldDoc: mat.documents.v1,
        meetingUtterances: rows,
        newDoc: mat.documents[draftKey],
      });
      if (draftKey === 'v3') {
        // M-1: UI directNewRefs stay strictly truthful (v3 does not mention stock transition)
        expect(res.items.find((i) => i.topicKey === 'stock_transition')?.directNewRefs).toHaveLength(0);
      }
      const cands = res.toCandidates();
      expect(cands.length).toBeGreaterThanOrEqual(7);
      for (const c of cands) {
        expect(c.old_refs.length + c.meeting_refs.length + c.new_refs.length).toBeGreaterThanOrEqual(1);
      }
    }

    // Empty newDoc.chunks boundary must not crash
    const emptyRes = compareThreeWay({
      oldDoc: mat.documents.v1,
      meetingUtterances: [],
      newDoc: { doc_id: 'doc_empty', version: 'v0', chunks: [] },
    });
    expect(emptyRes.items.length).toBeGreaterThanOrEqual(2);
    expect(() => emptyRes.toCandidates()).not.toThrow();

    const customRows = rows.map((r: any) =>
      r.utterance_id === 'utt_w29_03'
        ? { ...r, time_label: '10:05' }
        : r.utterance_id === 'utt_w29_04'
          ? { ...r, time_label: '10:20' }
          : r.utterance_id === 'utt_w29_06'
            ? { ...r, time_label: '11:02' }
            : r.utterance_id === 'utt_w29_07'
              ? { ...r, time_label: '11:18' }
              : r,
    );
    const customRes = compareThreeWay({
      oldDoc: mat.documents.v1,
      meetingUtterances: customRows,
      newDoc: mat.documents.v3,
    });
    expect(customRes.items.find((i) => i.topicKey === 'timeout_scope')?.meetingSummary).toContain('10:05+10:20');
    expect(customRes.items.find((i) => i.topicKey === 'payment_check_before_close')?.meetingSummary).toContain('11:02');
    expect(customRes.items.find((i) => i.topicKey === 'unknown_payment_retry')?.meetingSummary).toContain('11:18');
  });
});
