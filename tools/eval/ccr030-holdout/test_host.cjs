'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const { join } = require('node:path');
const { createHash } = require('node:crypto');
const { renderer, buildRefs, syntheticHost } = require('./host.cjs');
const { makeReader, validate, workerInput } = require('./reader.cjs');
const { decode, parseWire, runSynthetic, failureState } = require('./observe.cjs');

function packet(lines = ['决定退款期限改为7天。'], chunks = ['退款期限为3天。']) {
  const rows = lines.map((text,i) => ({ id:'U'+i, speaker:'A', start_ms:i, text }));
  const meeting = { id:'M1', status:'ended', source_mode:'live',
    started_at:1719999000000, ended_at:1719999300000, rows };
  const documents = chunks.length ? [{ id:'D1', kb_id:'K1', family:'F1', version:'V1', filename:'P0',
    updated_at:1719999100000, enabled:true, status:'ready',
    chunks: chunks.map((text,i) => ({ id:'C'+i, chunk_index:i, heading:'', text })) }] : [];
  return { snapshot_ref:'S1', snapshot:{ timepoint:1720000000000, topic:'', meetings:[meeting], documents } };
}
module.exports = { packet };

if (require.main === module) {
  test('R3-01-A both original renderer trees pin every file including the Worker', () => {
    for (const arm of ['baseline','candidate']) {
      const { manifest } = renderer(arm);
      const digest = () => createHash('sha256').update(JSON.stringify(manifest)).digest('hex');
      assert.equal(digest(), buildRefs[arm]);
      assert.equal(Object.keys(manifest).length, 11);
      const worker = Object.keys(manifest).find(k => k.includes('engine.worker'));
      assert.ok(worker);
      manifest[worker] = 'changed';
      assert.notEqual(digest(), buildRefs[arm]);
      delete manifest[worker];
      assert.notEqual(digest(), buildRefs[arm]);
    }
    for (const other of ['default','source','unpacked','__proto__']) assert.throws(() => renderer(other), /environment_gap/);
  });

  test('R3-01-B scope and Unicode limits fail closed before creation of a browser', () => {
    const tooMany = (n, value) => Array.from({ length:n }, () => value);
    assert.ok(validate(packet(tooMany(6000,'x'))));
    assert.ok(validate(packet(['😄'.repeat(120000)],['x'.repeat(360000)])));
    assert.throws(() => validate(packet(tooMany(6001,'x'))));
    assert.throws(() => validate(packet(['😄'.repeat(120000)+'x'])));
    assert.throws(() => validate(packet(['x'.repeat(240000)],['x'.repeat(360001)])));
    assert.ok(validate(packet(['x'],tooMany(400,'x'))));
    assert.throws(() => validate(packet(['x'],tooMany(401,'x'))));
    for (const edit of [
      s => s.meetings[0].status = 'active',
      s => s.meetings[0].source_mode = 'replay',
      s => s.meetings[0].rows[0].start_ms = 999999,
      s => s.meetings[0].rows[0].text = '\ud800',
      s => s.meetings[0].rows.push(s.meetings[0].rows[0]),
      s => s.meetings[0].rows[0].extra = 'answer',
      s => s.documents[0].filename = 'file.txt',
      s => s.documents[0].chunks[0].chunk_index = 1,
      s => s.documents[0].chunks[0].id = 'U0',
      s => s.documents[0].enabled = false,
      s => s.documents[0].updated_at = s.timepoint+1,
      s => s.documents[0].status = 'pending',
      s => s.documents.push({ ...s.documents[0], version:'V2' }),
      s => s.timepoint = Date.now()+60000,
      s => s.topic = '😄'.repeat(31),
    ]) {
      const p = packet();
      edit(p.snapshot);
      assert.throws(() => validate(p), /invalid_input/);
    }
    const multi = packet(['x'],['first','second']);
    multi.snapshot.documents[0].chunks.reverse();
    const { meetings } = multi.snapshot;
    meetings.push({ ...meetings[0], id:'M2', rows:[{ ...meetings[0].rows[0], id:'U2' }] });
    assert.throws(() => validate(multi));
    multi.snapshot.topic = 'x';
    assert.throws(() => validate(multi));
    meetings[1].started_at--;
    const data = workerInput(multi);
    assert.deepEqual(data.speeches.map(s => s.meetingId), ['M2','M1']);
    assert.deepEqual(data.baseline.map(s => s.chunkIndex), [0,1]);
  });

  test('R3-01-B read model has exactly five scoped GETs and no fallback across sessions', () => {
    const origin = 'http://127.0.0.1:50000', credential = 'synthetic', p = packet();
    const read = makeReader(p, origin, credential);
    const request = (path, changes) => read({ url:origin+'/api/v1/'+path, method:'GET',
      referer:origin+'/index.html', credential, ...changes });
    p.snapshot.meetings[0].rows[0].text = 'changed';
    const api = ['meetings?limit=50&offset=0','meetings/M1/utterances','kbs','kbs/K1/documents','documents/D1'];
    const denied = request('documents/unknown');
    assert.deepEqual(denied,{status:404,json:null,kind:'denied'});
    for (const path of api) {
      assert.equal(request(path).kind,'read');
      for (const change of [{credential:''},{credential:'old'},{method:'PUT'},{method:'POST'},{method:'DELETE'},
        {referer:'elsewhere'}, {url:'https://example.invalid/'}, {url:origin+'/api/v1/'+path+'?extra=1'}]) {
        assert.deepEqual(request(path,change),denied);
      }
    }
    for (const bad of ['meetings/M2/utterances','kbs/K2/documents','documents/D2','kbs/K1/documents/',
      'meetings?limit=500&offset=0','meetings?limit=50&offset=0&limit=50','terms/active?kb_ids=K2']) {
      assert.deepEqual(request(bad),denied);
    }
    assert.notEqual(request(api[1]).json.items[0].text,'changed');
    for (const path of ['settings','audio/devices','terms/active','terms/active?kb_ids=K1','meetings/current',
      ...['segments','qas','action-items','summary'].map(s => 'meetings/M1/'+s)]) {
      assert.equal(request(path).kind,'boot');
      assert.doesNotMatch(JSON.stringify(request(path)), /退款/);
    }
  });

  test('R3-01-C private pipe rejects duplicates, answers, UTF-8 faults and raw errors', () => {
    const p = packet();
    const json = JSON.stringify(p);
    assert.deepEqual(decode(Buffer.from(json)),p);
    assert.deepEqual(parseWire(Buffer.from('{"seq":1}')),{seq:1});
    for (const bad of ['{"a":9007199254740992}','{"n":1e500}','{"x":"\\ud800"}','{"\\ud800":1}',
      '{"outer":{"k":1,"\\u006b":2}}','[]','"unexpected"','{"secret":']) {
      assert.throws(() => parseWire(Buffer.from(bad)),/^Error: invalid_input$/);
    }
    assert.equal(failureState('missing',0),'missing');
    assert.equal(failureState('missing',1),'no_evidence');
    assert.equal(failureState('worker',0),'error');
    for (const bad of [Buffer.from([255]),Buffer.from('\ufeff'+json),Buffer.from(json.replace('"topic":',
      '"top\\u0069c":"","topic":')),Buffer.from(json.replace('1720000000000','1720000000000.0'))]) {
      assert.throws(() => decode(bad));
    }
    const invalid = spawnSync(process.execPath,[join(__dirname,'observe.cjs'),'candidate'],{
      input:JSON.stringify({...p,answer:'not-authorised',lane:'holdout'}), encoding:'utf8',windowsHide:true,
    });
    assert.equal(invalid.status,2);
    assert.equal(invalid.stdout,'');
    assert.equal(invalid.stderr.trim(),'invalid_input');
  });

  test('R3-01-C cold contexts, no J4, clipboard or retained session, denied replay', async () => {
    let first;
    for (const arm of ['candidate','baseline']) {
      const host = await syntheticHost(arm,packet());
      try {
        const { page, counts } = host;
        const conn = await page.evaluate(async () => {
          const bridge = window.copilotBridge;
          if (navigator.clipboard || bridge.decisionMemory || localStorage.getItem('first')) return null;
          localStorage.setItem('first','1');
          return bridge.getBackendConnection();
        });
        assert.ok(conn && conn.token);
        if (first) {
          assert.ok(first.token !== conn.token);
          const status = await page.evaluate(async token =>
            (await fetch('/api/v1/documents/D1',{headers:{'X-MC-Token':token}})).status,first.token);
          assert.equal(status,404);
          assert.equal(counts.denied,1);
        } else first = conn;
        assert.equal(counts.workers,0);
        assert.ok(counts.boot > 0 && counts.read > 0 && !counts.errors);
      } finally { await host.close(); }
      assert.ok(host.page.isClosed());
    }
  });

  test('R3-01-A/B both original builds click a real source; O contains only anonymous codes', async () => {
    for (const arm of ['candidate','baseline']) {
      const result = await runSynthetic(arm,packet());
      assert.equal(result.state,'ok',result.exception_code || arm);
      assert.equal(result.totals.panels.length, arm === 'baseline' ? 12 : 15);
      const first = result.rows[0];
      assert.equal(first.direct,true);
      assert.equal(first.links[0].positions[0].source,'C0');
      assert.equal(first.links[0].reason,null);
      assert.equal(result.rows.filter(row => row.kind === 'impact').length,1);
      assert.equal(result.before_merge,arm === 'candidate' ? 2 : null);
      assert.doesNotMatch(JSON.stringify(result), /退款|127\.0\.0\.1|token|http:|app\.asar|[A-Z]:\\/i);
    }
  });
  test('R3-01-A baseline has an explicit empty result distinct from missing panels', async () => {
    const out = await runSynthetic('baseline',packet(['大家好。'],[]));
    assert.equal(out.state,'ok');
    assert.equal(out.totals.panels.length,12);
    assert.equal(out.totals.panels.some(panel => panel.section === '疑似答复'),false);
    assert.deepEqual(out.rows,[]);
    assert.equal(out.before_merge,null);
  });
}
