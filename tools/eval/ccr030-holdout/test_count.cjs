'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { packet } = require('./test_host.cjs');
const { instrument, sourceFiles, compare, countAudit } = require('./count-audit.cjs');
const { runSynthetic } = require('./observe.cjs');

// The first 29 characters match. The later whitespace is immaterial to the
// draft identity but the statements themselves remain distinct before merging.
const first = '删除这是一条专用合成需求用于核实本地合并测试不同来源的发言记录内容？';
for (const [lines, before, after] of [
  [[first,first.replace('记录','记 录')],2,1],
  [[first,first.replace('记录','登记')],2,2],
  [['大家好。'],0,0],
]) {
  test('R3-03-A packaged Worker, AST and actual visible drafts ' + before + ' -> ' + after, async () => {
    const observed = await runSynthetic('candidate',packet(lines,[]));
    assert.equal(observed.state,'ok',observed.exception_code || 'result');
    assert.equal(observed.before_merge,before);
    assert.deepEqual(observed.totals.audit,{
      before_merge:before,after_merge:after,testable:0,equivalent:true,difference:null,
    });
    const cases = observed.rows.filter(row => row.kind === 'case' || row.kind === 'check');
    assert.equal(cases.length,after);
    if (after === 1) assert.deepEqual(cases[0].references,['U0','U1']);
    if (after === 2) assert.deepEqual(cases.map(row => row.references),[['U0'],['U1']]);
    if (!after) assert.deepEqual(observed.rows,[]);
  });
}

test('R3-03-A testable and incomplete drafts verified separately from impact checks', async () => {
  const out = await runSynthetic('candidate',packet(['决定会员提交101元退款时显示超限。'],[]));
  assert.equal(out.state,'ok',out.exception_code || 'result');
  assert.deepEqual(out.totals.audit,{
    before_merge:3,after_merge:3,testable:1,equivalent:true,difference:null,
  });
  assert.equal(out.rows.filter(row => row.kind === 'case').length,1);
  assert.equal(out.rows.filter(row => row.kind === 'check').length,2);
  assert.ok(out.rows.some(row => row.kind === 'impact'));
});

test('R3-03-B probe cannot move, double or disappear', () => {
  const input = sourceFiles().get('requirements.ts');
  const point = "incorporate(report.cases, review.cases, 'draft', identity);";
  assert.equal(instrument(input).split('__countDrafts(review.cases.length);').length,2);
  for (const replace of ['',point+point,point.replace('identity','alternative'),'// '+point]) {
    assert.throws(() => instrument(input.replace(point,replace)),/probe_unavailable/);
  }
});

test('R3-03-B missing probe, missing page, reordered or omitted source and report drift do not imply equality', () => {
  const draft = {kind:'positive', title:'x', given:'y', when:'z', then:'a', testable:true,
    missing:null, sourceIds:['U0','U1']};
  const report = { review:{ changes:[{},{}], cases:[draft] }, decisions:{ timeline:[1,2] } };
  const visible = {complete:true,drafts:[draft]};
  const check = (probes,ui=visible,counted=report) => compare(report,report,counted,probes,ui);
  assert.equal(check([1,1]).before_merge,2);
  for (const missing of [check([1]),check([1,0]),check([1,1],{...visible,complete:false})]) {
    assert.equal(missing.equivalent,null);
    assert.equal(missing.before_merge,null);
  }
  for (const sourceIds of [['U0'],['U1','U0'],['U0','U2']]) {
    const changed = { ...visible,drafts:[{...draft,sourceIds}] };
    assert.equal(check([1,1],changed).equivalent,false);
  }
  const drift = {...report,decisions:{timeline:[2,1]}};
  assert.equal(check([1,1],visible,drift).difference,'report');
  assert.equal(compare(null,report,report,[1,1],visible).equivalent,false);
});

test('R3-03-B a deliberately unfinished UI yields no merge count even with a real Worker result', async () => {
  const audit = await countAudit(packet(),{complete:false,drafts:[]});
  assert.equal(audit.before_merge,null);
  assert.equal(audit.equivalent,null);
  assert.equal(audit.difference,'incomplete');
});
