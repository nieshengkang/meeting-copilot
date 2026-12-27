'use strict';
// Neither renderer receives a ballot, G, a planned question, Q marks or a score.
const {spawnSync} = require('node:child_process');
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {exerciseObservation, packet} = require('./test_capture.cjs');
const {buildRefs} = require('./assets.cjs');

function py(code, value = {}) {
  const process = spawnSync('python', ['-B', '-X', 'utf8', '-c', code], {
    cwd:__dirname, encoding:'utf8', input:JSON.stringify(value),
    timeout:60000, maxBuffer:32*1024*1024,
  });
  assert.equal(process.status, 0, process.stderr);
  return JSON.parse(process.stdout);
}

test('32-14-E3 original synthetic selection -> two isolated Workers -> independent raw intake',
  {timeout:135000}, async (t) => {
    const input = py(`
import json
from test_freeze import fixture
s=fixture()[0]
row=next(r for r in s["selections"] if r["partition"]=="holdout" and r["replay_of"] is None)
print(json.dumps(dict(snapshot_ref=row["snapshot_ref"],snapshot=row["input"])))
`);
    assert.deepEqual(Object.keys(input).sort(), ['snapshot','snapshot_ref']);
    for (const sample of [input, packet()]) {
      const baseline = await exerciseObservation('baseline',structuredClone(sample));
      const candidate = await exerciseObservation('candidate',structuredClone(sample));
      for (const [arm, raw] of Object.entries({baseline, candidate})) {
        assert.equal(raw.state, 'ok', raw.exception_code || arm);
        assert.equal(raw.build_ref, buildRefs[arm]);
        assert.equal(raw.snapshot_ref, sample.snapshot_ref);
        if (sample !== input) assert.ok(raw.rows.length > 0);
      }
      const result = py(`
import sys,json
from wire import Rejected
from mapping import validate_observation, normalize
from test_quality import unmatched, missing
data=json.load(sys.stdin)
s,o=data["input"],data["candidate"]
validate_observation(s,o)
marks=unmatched(o)
assert len(marks)==len(o["rows"])
if data["whole_master"]:
    from test_freeze import fixture
    from algorithms import call
    intake,g,m,*_=fixture()
    assert g["inventory"][0]["snapshot_ref"]==s["snapshot_ref"]
    raw=[o]+[missing(r["snapshot_ref"]) for r in g["inventory"][1:]]
    rated=call("score",m,g,normalize(intake,g,raw,marks))
    assert rated["status"] != "PASS" and rated["missing"]
    assert len(m["targets"])==440
mutations = [data["baseline"], dict(o,build_ref="substitute"),
                dict(o, snapshot_ref="elsewhere")]
if o["rows"]: mutations.append(dict(o,rows=o["rows"][:-1]))
for wrong in mutations:
    try: validate_observation(s,wrong)
    except Rejected: continue
    raise AssertionError("unbound observation")
print(json.dumps({"seen":len(marks),"synthetic":True}))
`, {input:sample, candidate, baseline, whole_master:sample===input});
      assert.deepEqual(result,{seen:candidate.rows.length,synthetic:true});
      // Retain only counts for both fixtures. Empty reports remain observable.
      t.diagnostic(['synthetic', sample === input ? 'first-selection' : 'clause',
        'baseline_rows=' + baseline.rows.length, 'candidate_rows=' + candidate.rows.length,
        'mapped_rows=' + result.seen].join(' '));
    }
  });
